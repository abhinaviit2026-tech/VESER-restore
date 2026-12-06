"""
The provider contract (SOLID: this is the abstraction every consumer depends on).

A `ProviderAdapter` is constructed with a shared `httpx.AsyncClient` and exposes a
uniform surface. Capabilities a provider lacks default to raising
`CapabilityNotSupported`, which the router treats as "skip this candidate".

`ModelSpec` carries per-model pricing and context window so the gateway can cost
requests and the router can pick by context length — all without provider-specific
branching elsewhere.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx

from app.core.errors import CapabilityNotSupported
from app.providers.types import (
    Capability,
    ChatRequest,
    CompletionResult,
    EmbeddingRequest,
    EmbeddingResult,
    HealthStatus,
    StreamChunk,
)


@dataclass(frozen=True)
class ModelSpec:
    name: str
    context_window: int = 8192
    # USD per 1K tokens.
    input_cost_per_1k: float = 0.0
    output_cost_per_1k: float = 0.0


class ProviderAdapter(ABC):
    #: Unique provider id, e.g. "openai". Set by each subclass.
    name: str = "base"
    #: Models this adapter exposes (first is the default).
    models: tuple[ModelSpec, ...] = ()

    def __init__(self, client: httpx.AsyncClient):
        self._client = client
        self._model_index = {m.name: m for m in self.models}

    # ── Capability surface ──────────────────────────────────────────────────────
    @abstractmethod
    def capabilities(self) -> set[Capability]:
        ...

    @abstractmethod
    async def health(self) -> HealthStatus:
        ...

    async def generate(self, req: ChatRequest) -> CompletionResult:
        raise CapabilityNotSupported(f"{self.name} does not support chat generation")

    async def stream(self, req: ChatRequest) -> AsyncIterator[StreamChunk]:
        raise CapabilityNotSupported(f"{self.name} does not support streaming")
        yield  # pragma: no cover — makes this an async generator

    async def vision(self, req: ChatRequest) -> CompletionResult:
        raise CapabilityNotSupported(f"{self.name} does not support vision")

    async def embeddings(self, req: EmbeddingRequest) -> EmbeddingResult:
        raise CapabilityNotSupported(f"{self.name} does not support embeddings")

    # ── Helpers shared by all adapters ──────────────────────────────────────────
    @property
    def default_model(self) -> str:
        return self.models[0].name if self.models else ""

    def is_available(self) -> bool:
        """Whether the adapter is configured (e.g. API key present). Cheap, sync —
        used to exclude unconfigured providers from routing without a network call.
        Overridden by adapters that require credentials."""
        return True

    def spec_for(self, model: str | None) -> ModelSpec | None:
        if model and model in self._model_index:
            return self._model_index[model]
        return self.models[0] if self.models else None

    def cost(self, model: str, prompt_tokens: int, completion_tokens: int) -> float:
        spec = self.spec_for(model)
        if not spec:
            return 0.0
        return round(
            prompt_tokens / 1000 * spec.input_cost_per_1k
            + completion_tokens / 1000 * spec.output_cost_per_1k,
            8,
        )

    @staticmethod
    def estimate_tokens(text: str) -> int:
        """Rough fallback when a provider omits a usage block (~4 chars/token)."""
        return max(1, len(text) // 4)
