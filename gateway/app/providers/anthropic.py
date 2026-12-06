"""
Anthropic (Claude) adapter — Messages API. Distinct wire format: system prompt is
a top-level `system` field, `max_tokens` is required, auth via `x-api-key` +
`anthropic-version`, streaming via SSE event frames.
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
    ChatRequest,
    CompletionResult,
    HealthStatus,
    StreamChunk,
    TokenUsage,
)

_BASE = "https://api.anthropic.com/v1"
_VERSION = "2023-06-01"


class AnthropicAdapter(ProviderAdapter):
    name = "anthropic"
    supports_vision = True
    models = (
        ModelSpec("claude-opus-4-8", 200_000, 0.005, 0.025),
        ModelSpec("claude-sonnet-4-6", 200_000, 0.003, 0.015),
        ModelSpec("claude-haiku-4-5-20251001", 200_000, 0.0008, 0.004),
    )

    def __init__(self, client: httpx.AsyncClient):
        super().__init__(client)
        self.api_key = settings.anthropic_api_key

    def capabilities(self) -> set[Capability]:
        return {Capability.chat, Capability.stream, Capability.vision,
                Capability.tools}

    def is_available(self) -> bool:
        return bool(self.api_key)

    def _headers(self) -> dict[str, str]:
        return {"x-api-key": self.api_key or "", "anthropic-version": _VERSION,
                "content-type": "application/json"}

    def _body(self, req: ChatRequest, *, stream: bool) -> dict:
        system_parts, messages = [], []
        for m in req.messages:
            if m.role == "system":
                system_parts.append(m.content)
                continue
            role = "assistant" if m.role == "assistant" else "user"
            if m.images and self.supports_vision:
                blocks: list[dict] = [{"type": "text", "text": m.content}]
                for img in m.images:
                    blocks.append(self._image_block(img))
                messages.append({"role": role, "content": blocks})
            else:
                messages.append({"role": role, "content": m.content})
        body: dict = {
            "model": req.model or self.default_model,
            "messages": messages,
            "max_tokens": req.max_tokens or 1024,
            "temperature": req.temperature,
            "stream": stream,
        }
        if req.top_p is not None:
            body["top_p"] = req.top_p
        if req.stop:
            body["stop_sequences"] = req.stop
        if system_parts:
            body["system"] = "\n".join(system_parts)
        if req.tools:
            body["tools"] = req.tools
        return body

    @staticmethod
    def _image_block(img: str) -> dict:
        if img.startswith("data:"):
            header, b64 = img.split(",", 1)
            mime = header[5:].split(";")[0] or "image/png"
            return {"type": "image",
                    "source": {"type": "base64", "media_type": mime, "data": b64}}
        return {"type": "image", "source": {"type": "url", "url": img}}

    async def generate(self, req: ChatRequest) -> CompletionResult:
        model = req.model or self.default_model
        try:
            resp = await self._client.post(
                f"{_BASE}/messages", headers=self._headers(),
                json=self._body(req, stream=False))
        except httpx.HTTPError as e:
            raise ProviderError(f"anthropic request failed: {e}", provider=self.name)
        if resp.status_code >= 400:
            raise ProviderError(
                f"anthropic {resp.status_code}: {resp.text[:300]}",
                provider=self.name,
                retryable=resp.status_code >= 500 or resp.status_code == 429)
        data = resp.json()
        text = "".join(b.get("text", "") for b in data.get("content", [])
                       if b.get("type") == "text")
        u = data.get("usage", {})
        return CompletionResult(
            text=text, model=data.get("model", model), provider=self.name,
            usage=TokenUsage(prompt_tokens=u.get("input_tokens", 0),
                             completion_tokens=u.get("output_tokens", 0)),
            finish_reason=data.get("stop_reason", "stop"), raw=data)

    async def vision(self, req: ChatRequest) -> CompletionResult:
        return await self.generate(req)

    async def stream(self, req: ChatRequest) -> AsyncIterator[StreamChunk]:
        try:
            async with self._client.stream(
                "POST", f"{_BASE}/messages", headers=self._headers(),
                json=self._body(req, stream=True)) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", "ignore")
                    raise ProviderError(f"anthropic stream {resp.status_code}: {body[:200]}",
                                        provider=self.name, retryable=resp.status_code >= 500)
                prompt_toks = completion_toks = 0
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        evt = json.loads(line[len("data:"):].strip())
                    except json.JSONDecodeError:
                        continue
                    etype = evt.get("type")
                    if etype == "content_block_delta":
                        delta = evt.get("delta", {}).get("text", "")
                        if delta:
                            yield StreamChunk(delta=delta)
                    elif etype == "message_start":
                        prompt_toks = evt.get("message", {}).get("usage", {}).get(
                            "input_tokens", 0)
                    elif etype == "message_delta":
                        completion_toks = evt.get("usage", {}).get("output_tokens",
                                                                   completion_toks)
                    elif etype == "message_stop":
                        break
                yield StreamChunk(done=True, usage=TokenUsage(prompt_toks, completion_toks))
        except httpx.HTTPError as e:
            raise ProviderError(f"anthropic stream failed: {e}", provider=self.name)

    async def health(self) -> HealthStatus:
        if not self.is_available():
            return HealthStatus(healthy=False, detail="api key not configured")
        # Anthropic has no cheap health endpoint; treat configured key as healthy
        # (the circuit breaker will trip it if live calls start failing).
        return HealthStatus(healthy=True, detail="configured",
                            models=[m.name for m in self.models])
