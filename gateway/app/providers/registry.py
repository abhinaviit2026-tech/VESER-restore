"""
Provider registry — the single place that knows the set of adapters.

Adding a provider = add its class to `_ADAPTER_CLASSES`. Nothing else in the app
imports concrete adapters. The registry owns one shared `httpx.AsyncClient`
(connection pooling) handed to every adapter and closed on shutdown.
"""
from __future__ import annotations

import httpx

from app.core.config import settings
from app.providers.anthropic import AnthropicAdapter
from app.providers.base import ProviderAdapter
from app.providers.deepseek import DeepSeekAdapter
from app.providers.gemini import GeminiAdapter
from app.providers.groq import GroqAdapter
from app.providers.moonshot import MoonshotAdapter
from app.providers.openai import OpenAIAdapter
from app.providers.zhipu import ZhipuAdapter
from app.providers.litellm import LiteLLMAdapter

# Order is informational; the router decides priority via config.yaml.
_ADAPTER_CLASSES: tuple[type[ProviderAdapter], ...] = (
    GeminiAdapter,
    OpenAIAdapter,
    AnthropicAdapter,
    GroqAdapter,
    DeepSeekAdapter,
    MoonshotAdapter,
    ZhipuAdapter,
    LiteLLMAdapter,  # universal fallback — lowest priority
)


class ProviderRegistry:
    def __init__(self) -> None:
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(settings.request_timeout_s, connect=10.0),
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
        )
        self._adapters: dict[str, ProviderAdapter] = {
            cls.name: cls(self._client) for cls in _ADAPTER_CLASSES
        }

    def get(self, name: str) -> ProviderAdapter | None:
        return self._adapters.get(name)

    def all(self) -> list[ProviderAdapter]:
        return list(self._adapters.values())

    def names(self) -> list[str]:
        return list(self._adapters.keys())

    def available(self) -> list[ProviderAdapter]:
        """Adapters that are configured (credentials present / reachable host)."""
        return [a for a in self._adapters.values() if a.is_available()]

    async def aclose(self) -> None:
        await self._client.aclose()
