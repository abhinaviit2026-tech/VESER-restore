"""
Shared implementation for OpenAI-compatible providers.

OpenAI, Groq, DeepSeek, Moonshot (Kimi) and Zhipu (GLM) all speak the same
`/chat/completions` + `/embeddings` wire format. They differ only in base URL,
auth header, model list and which capabilities they expose — so each is a ~15
line subclass that sets class attributes. This is the Open/Closed principle in
action: new compatible providers need no new logic.
"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator

import httpx

from app.core.errors import ProviderError
from app.providers.base import ProviderAdapter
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


class OpenAICompatAdapter(ProviderAdapter):
    #: Override in subclasses.
    base_url: str = ""
    api_key: str | None = None
    embedding_model: str | None = None
    supports_vision: bool = False

    # ── capabilities / availability ─────────────────────────────────────────────
    def capabilities(self) -> set[Capability]:
        caps = {Capability.chat, Capability.stream, Capability.tools}
        if self.embedding_model:
            caps.add(Capability.embeddings)
        if self.supports_vision:
            caps.add(Capability.vision)
        return caps

    def is_available(self) -> bool:
        return bool(self.api_key)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"}

    # ── message conversion ──────────────────────────────────────────────────────
    def _to_wire_messages(self, messages: list[ChatMessage]) -> list[dict]:
        out: list[dict] = []
        for m in messages:
            if m.images and self.supports_vision:
                parts: list[dict] = [{"type": "text", "text": m.content}]
                for img in m.images:
                    parts.append({"type": "image_url", "image_url": {"url": img}})
                out.append({"role": m.role, "content": parts})
            else:
                out.append({"role": m.role, "content": m.content})
        return out

    def _payload(self, req: ChatRequest, *, stream: bool) -> dict:
        model = req.model or self.default_model
        payload: dict = {
            "model": model,
            "messages": self._to_wire_messages(req.messages),
            "temperature": req.temperature,
            "stream": stream,
        }
        if req.max_tokens:
            payload["max_tokens"] = req.max_tokens
        if req.top_p is not None:
            payload["top_p"] = req.top_p
        if req.stop:
            payload["stop"] = req.stop
        if req.tools:
            payload["tools"] = req.tools
        if stream:
            # Ask OpenAI-compatible servers to include usage in the final SSE frame.
            payload["stream_options"] = {"include_usage": True}
        return payload

    # ── chat ────────────────────────────────────────────────────────────────────
    async def generate(self, req: ChatRequest) -> CompletionResult:
        model = req.model or self.default_model
        try:
            resp = await self._client.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=self._payload(req, stream=False),
            )
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.name} request failed: {e}", provider=self.name)

        if resp.status_code >= 400:
            raise ProviderError(
                f"{self.name} returned {resp.status_code}: {resp.text[:300]}",
                provider=self.name,
                retryable=resp.status_code >= 500 or resp.status_code == 429,
            )

        data = resp.json()
        choice = data["choices"][0]
        text = choice.get("message", {}).get("content") or ""
        usage = data.get("usage") or {}
        return CompletionResult(
            text=text,
            model=data.get("model", model),
            provider=self.name,
            usage=TokenUsage(
                prompt_tokens=usage.get("prompt_tokens", self.estimate_tokens(
                    " ".join(m.content for m in req.messages))),
                completion_tokens=usage.get("completion_tokens", self.estimate_tokens(text)),
            ),
            finish_reason=choice.get("finish_reason", "stop"),
            raw=data,
        )

    async def vision(self, req: ChatRequest) -> CompletionResult:
        if not self.supports_vision:
            return await super().vision(req)
        return await self.generate(req)

    async def stream(self, req: ChatRequest) -> AsyncIterator[StreamChunk]:
        model = req.model or self.default_model
        try:
            async with self._client.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=self._payload(req, stream=True),
            ) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", "ignore")
                    raise ProviderError(
                        f"{self.name} stream {resp.status_code}: {body[:300]}",
                        provider=self.name,
                        retryable=resp.status_code >= 500 or resp.status_code == 429,
                    )
                usage: TokenUsage | None = None
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[len("data:"):].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if chunk.get("usage"):
                        u = chunk["usage"]
                        usage = TokenUsage(u.get("prompt_tokens", 0),
                                           u.get("completion_tokens", 0))
                    choices = chunk.get("choices") or []
                    if choices:
                        delta = choices[0].get("delta", {}).get("content")
                        if delta:
                            yield StreamChunk(delta=delta)
                yield StreamChunk(done=True, usage=usage)
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.name} stream failed: {e}", provider=self.name)

    # ── embeddings ──────────────────────────────────────────────────────────────
    async def embeddings(self, req: EmbeddingRequest) -> EmbeddingResult:
        if not self.embedding_model:
            return await super().embeddings(req)
        model = req.model or self.embedding_model
        try:
            resp = await self._client.post(
                f"{self.base_url}/embeddings",
                headers=self._headers(),
                json={"model": model, "input": req.inputs},
            )
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.name} embeddings failed: {e}", provider=self.name)
        if resp.status_code >= 400:
            raise ProviderError(
                f"{self.name} embeddings {resp.status_code}: {resp.text[:200]}",
                provider=self.name, retryable=resp.status_code >= 500)
        data = resp.json()
        vectors = [d["embedding"] for d in data.get("data", [])]
        usage = data.get("usage") or {}
        return EmbeddingResult(
            vectors=vectors, model=data.get("model", model), provider=self.name,
            usage=TokenUsage(prompt_tokens=usage.get("prompt_tokens", 0)),
        )

    # ── health ──────────────────────────────────────────────────────────────────
    async def health(self) -> HealthStatus:
        if not self.is_available():
            return HealthStatus(healthy=False, detail="api key not configured")
        try:
            resp = await self._client.get(
                f"{self.base_url}/models", headers=self._headers(), timeout=8.0)
            ok = resp.status_code < 500
            return HealthStatus(healthy=ok, detail=f"http {resp.status_code}",
                                models=[m.name for m in self.models])
        except httpx.HTTPError as e:
            return HealthStatus(healthy=False, detail=str(e))
