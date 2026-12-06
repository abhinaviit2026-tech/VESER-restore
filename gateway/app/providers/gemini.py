"""
Google Gemini adapter (generativelanguage v1beta REST). Distinct wire format:
system prompt → `system_instruction`, messages → `contents` with role "user"/
"model", and streaming via `streamGenerateContent?alt=sse`.
"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator

import httpx

from app.core.config import settings
from app.core.errors import ProviderError
from app.providers.base import ModelSpec, ProviderAdapter
from app.providers.types import (
    Capability,
    ChatMessage,
    ChatRequest,
    CompletionResult,
    EmbeddingRequest,
    EmbeddingResult,
    HealthStatus,
    StreamChunk,
    TokenUsage,
)

_BASE = "https://generativelanguage.googleapis.com/v1beta"


class GeminiAdapter(ProviderAdapter):
    name = "gemini"
    supports_vision = True
    models = (
        ModelSpec("gemini-2.5-flash", 1_000_000, 0.0003, 0.0025),
        ModelSpec("gemini-2.5-pro", 2_000_000, 0.00125, 0.01),
        ModelSpec("gemini-2.0-flash", 1_000_000, 0.0001, 0.0004),
    )
    embedding_model = "text-embedding-004"

    def __init__(self, client: httpx.AsyncClient):
        super().__init__(client)
        self.api_key = settings.gemini_api_key

    def capabilities(self) -> set[Capability]:
        return {Capability.chat, Capability.stream, Capability.vision,
                Capability.embeddings, Capability.tools}

    def is_available(self) -> bool:
        return bool(self.api_key)

    # ── conversion ──────────────────────────────────────────────────────────────
    def _build_body(self, req: ChatRequest) -> dict:
        contents: list[dict] = []
        system_parts: list[str] = []
        for m in req.messages:
            if m.role == "system":
                system_parts.append(m.content)
                continue
            role = "model" if m.role == "assistant" else "user"
            parts: list[dict] = [{"text": m.content}]
            for img in m.images:
                parts.append(self._image_part(img))
            contents.append({"role": role, "parts": parts})
        body: dict = {
            "contents": contents,
            "generationConfig": {"temperature": req.temperature},
        }
        if req.max_tokens:
            body["generationConfig"]["maxOutputTokens"] = req.max_tokens
        if req.top_p is not None:
            body["generationConfig"]["topP"] = req.top_p
        if req.stop:
            body["generationConfig"]["stopSequences"] = req.stop
        if system_parts:
            body["system_instruction"] = {"parts": [{"text": "\n".join(system_parts)}]}
        return body

    @staticmethod
    def _image_part(img: str) -> dict:
        if img.startswith("data:"):
            header, b64 = img.split(",", 1)
            mime = header[5:].split(";")[0] or "image/png"
            return {"inline_data": {"mime_type": mime, "data": b64}}
        return {"file_data": {"file_uri": img}}

    @staticmethod
    def _extract_text(data: dict) -> str:
        try:
            parts = data["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts)
        except (KeyError, IndexError):
            return ""

    @staticmethod
    def _usage(data: dict) -> TokenUsage:
        u = data.get("usageMetadata", {})
        return TokenUsage(prompt_tokens=u.get("promptTokenCount", 0),
                          completion_tokens=u.get("candidatesTokenCount", 0))

    # ── chat ────────────────────────────────────────────────────────────────────
    async def generate(self, req: ChatRequest) -> CompletionResult:
        model = req.model or self.default_model
        url = f"{_BASE}/models/{model}:generateContent?key={self.api_key}"
        try:
            resp = await self._client.post(url, json=self._build_body(req))
        except httpx.HTTPError as e:
            raise ProviderError(f"gemini request failed: {e}", provider=self.name)
        if resp.status_code >= 400:
            raise ProviderError(
                f"gemini {resp.status_code}: {resp.text[:300]}",
                provider=self.name,
                retryable=resp.status_code >= 500 or resp.status_code == 429)
        data = resp.json()
        return CompletionResult(
            text=self._extract_text(data), model=model, provider=self.name,
            usage=self._usage(data), raw=data)

    async def vision(self, req: ChatRequest) -> CompletionResult:
        return await self.generate(req)

    async def stream(self, req: ChatRequest) -> AsyncIterator[StreamChunk]:
        model = req.model or self.default_model
        url = (f"{_BASE}/models/{model}:streamGenerateContent"
               f"?alt=sse&key={self.api_key}")
        try:
            async with self._client.stream("POST", url, json=self._build_body(req)) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", "ignore")
                    raise ProviderError(f"gemini stream {resp.status_code}: {body[:200]}",
                                        provider=self.name, retryable=resp.status_code >= 500)
                usage: TokenUsage | None = None
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        chunk = json.loads(line[len("data:"):].strip())
                    except json.JSONDecodeError:
                        continue
                    text = self._extract_text(chunk)
                    if text:
                        yield StreamChunk(delta=text)
                    if chunk.get("usageMetadata"):
                        usage = self._usage(chunk)
                yield StreamChunk(done=True, usage=usage)
        except httpx.HTTPError as e:
            raise ProviderError(f"gemini stream failed: {e}", provider=self.name)

    async def embeddings(self, req: EmbeddingRequest) -> EmbeddingResult:
        model = req.model or self.embedding_model
        vectors: list[list[float]] = []
        for text in req.inputs:
            url = f"{_BASE}/models/{model}:embedContent?key={self.api_key}"
            try:
                resp = await self._client.post(
                    url, json={"model": f"models/{model}",
                               "content": {"parts": [{"text": text}]}})
            except httpx.HTTPError as e:
                raise ProviderError(f"gemini embeddings failed: {e}", provider=self.name)
            if resp.status_code >= 400:
                raise ProviderError(f"gemini embeddings {resp.status_code}",
                                    provider=self.name, retryable=resp.status_code >= 500)
            vectors.append(resp.json().get("embedding", {}).get("values", []))
        return EmbeddingResult(vectors=vectors, model=model, provider=self.name)

    async def health(self) -> HealthStatus:
        if not self.is_available():
            return HealthStatus(healthy=False, detail="api key not configured")
        try:
            resp = await self._client.get(
                f"{_BASE}/models?key={self.api_key}", timeout=8.0)
            return HealthStatus(healthy=resp.status_code < 500,
                                detail=f"http {resp.status_code}",
                                models=[m.name for m in self.models])
        except httpx.HTTPError as e:
            return HealthStatus(healthy=False, detail=str(e))
