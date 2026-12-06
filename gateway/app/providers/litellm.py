"""
LiteLLM Universal Provider Adapter
===================================

A single adapter that can replace *every* individual provider adapter by routing
through the ``litellm`` library.  LiteLLM supports 100+ LLM providers (OpenAI,
Anthropic, Gemini, Ollama, Cohere, Replicate, HuggingFace, Azure, Bedrock …)
with a unified ``acompletion()`` interface.

**When to use this instead of dedicated adapters:**

* You want one adapter that handles *all* providers — fewer moving parts.
* You need litellm's built-in rate-limiting, fallbacks, budget tracking, or
  caching without reimplementing them in each adapter.
* You are adding a niche provider for which we have no dedicated adapter.

**Configuration:**

* Install: ``pip install litellm``
* Set each provider's API key in the environment as litellm expects it
  (``OPENAI_API_KEY``, ``ANTHROPIC_API_KEY``, ``GEMINI_API_KEY``, etc.).
* Optionally set ``LITELLM_MODEL_MAP`` as a JSON string to alias gateway model
  names to litellm model identifiers, e.g.::

      LITELLM_MODEL_MAP='{"fast":"gpt-4o-mini","smart":"claude-sonnet-4-20250514"}'

The adapter is registered with the **lowest priority** in the registry so that
dedicated adapters take precedence when available.  If no dedicated adapter
handles a model the router can fall back to LiteLLM.
"""
from __future__ import annotations

import json
import logging
import os
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.providers.base import ModelSpec, ProviderAdapter
from app.providers.types import (
    Capability,
    ChatRequest,
    CompletionResult,
    HealthStatus,
    StreamChunk,
    TokenUsage,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lazy import gate — keeps the adapter importable even when litellm is absent.
# ---------------------------------------------------------------------------
_litellm: Any = None
_litellm_available: bool | None = None  # tri-state: None = not yet probed


def _ensure_litellm() -> bool:
    """Try to import litellm once and cache the result."""
    global _litellm, _litellm_available
    if _litellm_available is not None:
        return _litellm_available
    try:
        import litellm as _mod  # noqa: WPS433

        _litellm = _mod
        _litellm_available = True
        # Suppress litellm's noisy debug logging by default.
        _mod.suppress_debug_info = True
    except ImportError:
        _litellm_available = False
        logger.info("litellm is not installed — LiteLLMAdapter will be unavailable.")
    return _litellm_available


def _load_model_map() -> dict[str, str]:
    """Parse ``LITELLM_MODEL_MAP`` env var (JSON string) into a dict."""
    raw = os.environ.get("LITELLM_MODEL_MAP", "")
    if not raw:
        return {}
    try:
        mapping = json.loads(raw)
        if isinstance(mapping, dict):
            return {str(k): str(v) for k, v in mapping.items()}
        logger.warning("LITELLM_MODEL_MAP is not a JSON object — ignoring.")
    except json.JSONDecodeError as exc:
        logger.warning("LITELLM_MODEL_MAP is invalid JSON: %s", exc)
    return {}


# ---------------------------------------------------------------------------
# Adapter
# ---------------------------------------------------------------------------

class LiteLLMAdapter(ProviderAdapter):
    """Universal provider adapter powered by the *litellm* library.

    Routes any ``ChatRequest`` to the appropriate backend via
    ``litellm.acompletion`` / ``litellm.acompletion(stream=True)``.
    """

    name: str = "litellm"

    # We don't enumerate models statically — litellm handles 100+ providers.
    models: tuple[ModelSpec, ...] = ()

    def __init__(self, client: httpx.AsyncClient) -> None:
        super().__init__(client)
        _ensure_litellm()
        self._model_map: dict[str, str] = _load_model_map()

    # ── Capability surface ──────────────────────────────────────────────────

    def capabilities(self) -> set[Capability]:
        caps = {Capability.chat, Capability.stream}
        # LiteLLM supports tools & vision for providers that support them.
        caps.add(Capability.tools)
        caps.add(Capability.vision)
        return caps

    def is_available(self) -> bool:
        """Returns ``True`` when litellm is importable **and** at least one
        provider key appears to be configured (or a model map was supplied,
        implying the user knows what they're doing)."""
        if not _ensure_litellm():
            return False
        # Quick heuristic: check for well-known API key env vars.
        _KNOWN_KEYS = (
            "OPENAI_API_KEY",
            "ANTHROPIC_API_KEY",
            "GEMINI_API_KEY",
            "GOOGLE_API_KEY",
            "AZURE_API_KEY",
            "COHERE_API_KEY",
            "REPLICATE_API_KEY",
            "HUGGINGFACE_API_KEY",
            "GROQ_API_KEY",
            "DEEPSEEK_API_KEY",
            "OLLAMA_API_BASE",
            "MISTRAL_API_KEY",
        )
        if self._model_map:
            return True
        return any(os.environ.get(k) for k in _KNOWN_KEYS)

    async def health(self) -> HealthStatus:
        if not self.is_available():
            return HealthStatus(healthy=False, detail="litellm unavailable or no credentials")
        return HealthStatus(healthy=True, detail="litellm ready", models=list(self._model_map.keys()))

    # ── Chat ────────────────────────────────────────────────────────────────

    async def generate(self, req: ChatRequest) -> CompletionResult:
        """Non-streaming completion via ``litellm.acompletion``."""
        model = self._resolve_model(req.model)
        kwargs = self._build_kwargs(req, model, stream=False)
        response = await _litellm.acompletion(**kwargs)
        return self._parse_response(response, model)

    async def stream(self, req: ChatRequest) -> AsyncIterator[StreamChunk]:
        """Streaming completion via ``litellm.acompletion(stream=True)``."""
        model = self._resolve_model(req.model)
        kwargs = self._build_kwargs(req, model, stream=True)
        response = await _litellm.acompletion(**kwargs)

        async for chunk in response:
            delta = chunk.choices[0].delta if chunk.choices else None
            content = getattr(delta, "content", None) or ""
            finish = getattr(chunk.choices[0], "finish_reason", None) if chunk.choices else None
            done = finish is not None

            usage = None
            if done and hasattr(chunk, "usage") and chunk.usage:
                usage = TokenUsage(
                    prompt_tokens=getattr(chunk.usage, "prompt_tokens", 0) or 0,
                    completion_tokens=getattr(chunk.usage, "completion_tokens", 0) or 0,
                )

            yield StreamChunk(delta=content, done=done, usage=usage)

    # ── Vision (delegate to generate — litellm handles multimodal) ──────────

    async def vision(self, req: ChatRequest) -> CompletionResult:
        return await self.generate(req)

    # ── Internal helpers ────────────────────────────────────────────────────

    def _resolve_model(self, model: str | None) -> str:
        """Resolve through model map, falling back to the raw name."""
        if model and model in self._model_map:
            return self._model_map[model]
        return model or "gpt-4o-mini"  # sensible default

    def _build_kwargs(self, req: ChatRequest, model: str, *, stream: bool) -> dict[str, Any]:
        """Translate the gateway ``ChatRequest`` into litellm kwargs."""
        messages: list[dict[str, Any]] = []
        for msg in req.messages:
            entry: dict[str, Any] = {"role": msg.role}
            if msg.images:
                # Multimodal content format expected by litellm / OpenAI.
                content_parts: list[dict[str, Any]] = []
                if msg.content:
                    content_parts.append({"type": "text", "text": msg.content})
                for img in msg.images:
                    content_parts.append({
                        "type": "image_url",
                        "image_url": {"url": img},
                    })
                entry["content"] = content_parts
            else:
                entry["content"] = msg.content
            messages.append(entry)

        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": req.temperature,
            "stream": stream,
        }
        if req.max_tokens is not None:
            kwargs["max_tokens"] = req.max_tokens
        if req.top_p is not None:
            kwargs["top_p"] = req.top_p
        if req.stop:
            kwargs["stop"] = req.stop
        if req.tools:
            kwargs["tools"] = req.tools

        # Pass through any extra kwargs the router attached.
        kwargs.update(req.extra)
        return kwargs

    @staticmethod
    def _parse_response(response: Any, model: str) -> CompletionResult:
        """Convert a litellm ``ModelResponse`` to our ``CompletionResult``."""
        choice = response.choices[0] if response.choices else None
        text = choice.message.content if choice and choice.message else ""
        finish = choice.finish_reason if choice else "stop"

        usage = TokenUsage()
        if hasattr(response, "usage") and response.usage:
            usage = TokenUsage(
                prompt_tokens=getattr(response.usage, "prompt_tokens", 0) or 0,
                completion_tokens=getattr(response.usage, "completion_tokens", 0) or 0,
            )

        return CompletionResult(
            text=text or "",
            model=getattr(response, "model", model) or model,
            provider="litellm",
            usage=usage,
            finish_reason=finish or "stop",
            raw=response.model_dump() if hasattr(response, "model_dump") else {},
        )
