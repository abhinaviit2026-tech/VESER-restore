"""
ModelRouter — turns a request into an ordered fallback chain of (provider, model).

It does NOT make network calls. It combines:
  • the classifier (what kind of request is this?),
  • the policy/config.yaml (which models serve that task, and the scoring weights),
  • live provider stats (success rate, latency, circuit state),
  • the caller's subscription (which providers are allowed),
  • provider availability + capability support,
and returns a ranked list the executor walks until one succeeds.

Selection is fully data-driven: changing routing means editing config.yaml.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from app.core.config import settings
from app.providers.registry import ProviderRegistry
from app.providers.types import Capability, ChatRequest
from app.router.classifier import Classification, classify
from app.router.policy import Candidate, Policy, load_policy


@dataclass
class StatSnapshot:
    success_rate: float = 1.0
    ewma_latency_ms: float = 0.0
    circuit_state: str = "closed"  # closed | open | half_open


class StatsView(Protocol):
    def snapshot(self, provider: str, model: str) -> StatSnapshot: ...


class _NoStats:
    """Default when no stats backend is wired (e.g. unit tests)."""
    def snapshot(self, provider: str, model: str) -> StatSnapshot:
        return StatSnapshot()


@dataclass
class RouteCandidate:
    provider: str
    model: str
    score: float


@dataclass
class RoutePlan:
    classification: Classification
    mode: str
    chain: list[RouteCandidate] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not self.chain


class ModelRouter:
    def __init__(self, registry: ProviderRegistry, stats: StatsView | None = None,
                 policy: Policy | None = None):
        self._registry = registry
        self._stats = stats or _NoStats()
        self._policy = policy or load_policy()

    @property
    def policy(self) -> Policy:
        return self._policy

    def set_policy(self, policy: Policy) -> None:
        self._policy = policy

    # ── public API ──────────────────────────────────────────────────────────────
    def route(
        self,
        req: ChatRequest,
        *,
        mode: str = "auto",
        allowed_providers: set[str] | None = None,
        required_capability: Capability = Capability.chat,
    ) -> RoutePlan:
        cls = classify(req, self._policy.long_context_threshold)
        candidates = list(self._policy.candidates(cls.task))

        # Explicit model request: honour it first, then fall back to the task chain.
        if req.model:
            explicit = self._candidate_for_model(req.model)
            if explicit:
                candidates = [explicit] + [c for c in candidates
                                           if c.model != req.model]

        mode_spec = self._policy.mode(mode)
        weights = self._policy.weights_for(mode)
        allowed = allowed_providers if allowed_providers is not None else None

        scored: list[RouteCandidate] = []
        for c in candidates:
            if not self._eligible(c, mode_spec, allowed, required_capability, cls):
                continue
            scored.append(RouteCandidate(c.provider, c.model,
                                         self._score(c, weights, mode_spec)))

        # Highest score first; stable so config order breaks ties.
        scored.sort(key=lambda rc: rc.score, reverse=True)
        chain = scored[: settings.max_fallback_attempts]
        return RoutePlan(classification=cls, mode=mode, chain=chain)

    # ── internals ───────────────────────────────────────────────────────────────
    def _candidate_for_model(self, model: str) -> Candidate | None:
        for adapter in self._registry.all():
            if adapter.spec_for(model) and model in {m.name for m in adapter.models}:
                return Candidate(provider=adapter.name, model=model, quality=0.85)
        return None

    def _eligible(self, c: Candidate, mode_spec, allowed, cap, cls) -> bool:
        adapter = self._registry.get(c.provider)
        if adapter is None or not adapter.is_available():
            return False
        if mode_spec.only and c.provider not in mode_spec.only:
            return False
        if allowed is not None and c.provider not in allowed:
            return False
        if cap not in adapter.capabilities():
            return False
        # Vision tasks require a vision-capable model.
        if cls.task == "vision" and Capability.vision not in adapter.capabilities():
            return False
        if self._stats.snapshot(c.provider, c.model).circuit_state == "open":
            return False
        return True

    def _score(self, c: Candidate, weights: dict[str, float], mode_spec) -> float:
        adapter = self._registry.get(c.provider)
        snap = self._stats.snapshot(c.provider, c.model)

        quality = c.quality
        uptime = snap.success_rate
        latency_score = 1.0 / (1.0 + snap.ewma_latency_ms / 1000.0)
        spec = adapter.spec_for(c.model) if adapter else None
        avg_cost = ((spec.input_cost_per_1k + spec.output_cost_per_1k) / 2) if spec else 0.0
        cost_score = 1.0 / (1.0 + avg_cost * 100.0)

        score = (
            weights.get("quality", 0) * quality
            + weights.get("uptime", 0) * uptime
            + weights.get("latency", 0) * latency_score
            + weights.get("cost", 0) * cost_score
        )
        if mode_spec.prefer and c.provider in mode_spec.prefer:
            # Soft boost that respects the prefer ordering.
            rank = mode_spec.prefer.index(c.provider)
            score += 0.05 * (len(mode_spec.prefer) - rank) / len(mode_spec.prefer)
        if snap.circuit_state == "half_open":
            score *= self._policy.half_open_penalty
        return round(score, 6)
