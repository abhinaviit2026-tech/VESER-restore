"""
Inference orchestration — walks the router's fallback chain and runs the call.

Responsibilities (and nothing else — persistence/billing live in the route):
  • try candidates in order, honouring the circuit breaker,
  • bounded retries per provider for *retryable* failures,
  • per-call timeout,
  • record success/failure into the stats tracker (feeds future routing),
  • emit latency/fallback metrics.

Streaming fallback is "first-token commit": we may fall back to another provider
while no token has been emitted yet; once the stream has produced output we are
committed to that provider (you cannot un-send bytes to the client).
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace

from app.core import metrics
from app.core.config import settings
from app.core.errors import AllProvidersFailedError, CapabilityNotSupported, ProviderError
from app.core.logging import get_logger
from app.providers.registry import ProviderRegistry
from app.providers.types import ChatRequest, CompletionResult, StreamChunk, TokenUsage
from app.router.router import RouteCandidate
from app.services.circuit_breaker import ProviderStatsTracker

log = get_logger("inference")


@dataclass
class ExecOutcome:
    result: CompletionResult
    candidate: RouteCandidate
    latency_ms: float
    attempts: int


class InferenceService:
    def __init__(self, registry: ProviderRegistry, stats: ProviderStatsTracker):
        self._registry = registry
        self._stats = stats

    # ── non-streaming ───────────────────────────────────────────────────────────
    async def complete(self, req: ChatRequest,
                       chain: list[RouteCandidate]) -> ExecOutcome:
        last_err: Exception | None = None
        attempts = 0
        for idx, cand in enumerate(chain):
            if not self._stats.allow(cand.provider, cand.model):
                continue
            adapter = self._registry.get(cand.provider)
            if adapter is None:
                continue
            creq = replace(req, model=cand.model)
            for _retry in range(1 + settings.retries_per_provider):
                attempts += 1
                t0 = time.perf_counter()
                try:
                    result = await asyncio.wait_for(
                        adapter.generate(creq), timeout=settings.request_timeout_s)
                    latency = (time.perf_counter() - t0) * 1000
                    self._stats.record_success(cand.provider, cand.model, latency)
                    metrics.PROVIDER_LATENCY.labels(cand.provider, cand.model).observe(
                        latency / 1000)
                    if idx > 0:
                        metrics.FALLBACKS.labels(chain[0].provider, cand.provider).inc()
                    return ExecOutcome(result, cand, latency, attempts)
                except (ProviderError, asyncio.TimeoutError,
                        CapabilityNotSupported) as e:
                    self._stats.record_failure(cand.provider, cand.model)
                    last_err = e
                    log.warning("provider_call_failed", provider=cand.provider,
                                model=cand.model, error=str(e))
                    if isinstance(e, ProviderError) and not e.retryable:
                        break  # don't retry same provider; move to next candidate
        raise AllProvidersFailedError(
            "All candidate providers failed.",
            details={"last_error": str(last_err) if last_err else None})

    # ── streaming ───────────────────────────────────────────────────────────────
    async def stream(self, req: ChatRequest,
                     chain: list[RouteCandidate]) -> AsyncIterator[tuple[StreamChunk, RouteCandidate]]:
        last_err: Exception | None = None
        for idx, cand in enumerate(chain):
            if not self._stats.allow(cand.provider, cand.model):
                continue
            adapter = self._registry.get(cand.provider)
            if adapter is None:
                continue
            creq = replace(req, model=cand.model)
            started = False
            t0 = time.perf_counter()
            try:
                async for chunk in adapter.stream(creq):
                    started = True
                    yield chunk, cand
                latency = (time.perf_counter() - t0) * 1000
                self._stats.record_success(cand.provider, cand.model, latency)
                if idx > 0:
                    metrics.FALLBACKS.labels(chain[0].provider, cand.provider).inc()
                return
            except (ProviderError, asyncio.TimeoutError, CapabilityNotSupported) as e:
                self._stats.record_failure(cand.provider, cand.model)
                last_err = e
                log.warning("provider_stream_failed", provider=cand.provider,
                            model=cand.model, started=started, error=str(e))
                if started:
                    # Already emitted bytes — cannot switch providers now.
                    raise
                continue
        raise AllProvidersFailedError(
            "All candidate providers failed (stream).",
            details={"last_error": str(last_err) if last_err else None})
