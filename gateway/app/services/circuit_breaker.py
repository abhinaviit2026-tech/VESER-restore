"""
Provider stats tracker + circuit breaker (one object, two roles).

It is the SAME instance the router reads for scoring (`snapshot`) and the executor
writes to after each call (`record_success` / `record_failure`). Keeping it in
process memory means the hot path never hits the DB; `/v1/providers/status`
exposes it, and it can be snapshotted to `provider_stats` for durability.

Circuit model per (provider, model):
  closed → (N consecutive failures) → open → (cooldown elapses) → half_open
  half_open → success → closed   |   half_open → failure → open
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from app.core.config import settings
from app.db.models.enums import CircuitState
from app.router.router import StatSnapshot

_EWMA_ALPHA = 0.3


@dataclass
class _Stat:
    success: int = 0
    failure: int = 0
    consecutive_failures: int = 0
    ewma_latency_ms: float = 0.0
    state: CircuitState = CircuitState.closed
    opened_at: float = 0.0
    last_ok: float = 0.0

    @property
    def total(self) -> int:
        return self.success + self.failure

    @property
    def success_rate(self) -> float:
        return self.success / self.total if self.total else 1.0


class ProviderStatsTracker:
    def __init__(self) -> None:
        self._stats: dict[tuple[str, str], _Stat] = {}
        self._lock = threading.Lock()

    def _get(self, provider: str, model: str) -> _Stat:
        key = (provider, model)
        st = self._stats.get(key)
        if st is None:
            st = _Stat()
            self._stats[key] = st
        return st

    def _maybe_half_open(self, st: _Stat) -> None:
        if (st.state == CircuitState.open
                and time.time() - st.opened_at >= settings.circuit_reset_after_s):
            st.state = CircuitState.half_open

    # ── read side (router) ──────────────────────────────────────────────────────
    def snapshot(self, provider: str, model: str) -> StatSnapshot:
        with self._lock:
            st = self._get(provider, model)
            self._maybe_half_open(st)
            return StatSnapshot(
                success_rate=st.success_rate,
                ewma_latency_ms=st.ewma_latency_ms,
                circuit_state=st.state.value,
            )

    def allow(self, provider: str, model: str) -> bool:
        with self._lock:
            st = self._get(provider, model)
            self._maybe_half_open(st)
            return st.state != CircuitState.open

    # ── write side (executor) ───────────────────────────────────────────────────
    def record_success(self, provider: str, model: str, latency_ms: float) -> None:
        with self._lock:
            st = self._get(provider, model)
            st.success += 1
            st.consecutive_failures = 0
            st.last_ok = time.time()
            st.ewma_latency_ms = (
                latency_ms if st.ewma_latency_ms == 0
                else _EWMA_ALPHA * latency_ms + (1 - _EWMA_ALPHA) * st.ewma_latency_ms
            )
            st.state = CircuitState.closed

    def record_failure(self, provider: str, model: str) -> None:
        with self._lock:
            st = self._get(provider, model)
            st.failure += 1
            st.consecutive_failures += 1
            if (st.state == CircuitState.half_open
                    or st.consecutive_failures >= settings.circuit_fail_threshold):
                st.state = CircuitState.open
                st.opened_at = time.time()

    # ── introspection (status endpoint) ─────────────────────────────────────────
    def statuses(self) -> list[dict]:
        with self._lock:
            out = []
            for (provider, model), st in self._stats.items():
                self._maybe_half_open(st)
                out.append({
                    "provider": provider, "model": model,
                    "circuit_state": st.state.value,
                    "success": st.success, "failure": st.failure,
                    "success_rate": round(st.success_rate, 4),
                    "ewma_latency_ms": round(st.ewma_latency_ms, 1),
                })
            return out
