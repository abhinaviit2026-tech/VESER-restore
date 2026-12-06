"""
Prometheus metrics. Exposed at /metrics. Cardinality is kept low (provider,
model, status, task) so the series count stays bounded.
"""
from __future__ import annotations

from prometheus_client import Counter, Histogram

REQUESTS = Counter(
    "vesper_requests_total",
    "Total inference requests handled by the gateway",
    ["task", "mode", "status"],
)

PROVIDER_CALLS = Counter(
    "vesper_provider_calls_total",
    "Provider adapter calls",
    ["provider", "model", "status"],
)

PROVIDER_LATENCY = Histogram(
    "vesper_provider_latency_seconds",
    "Provider call latency in seconds",
    ["provider", "model"],
    buckets=(0.1, 0.25, 0.5, 1, 2, 4, 8, 16, 32, 64),
)

TOKENS = Counter(
    "vesper_tokens_total",
    "Tokens processed",
    ["provider", "model", "kind"],  # kind = prompt | completion
)

FALLBACKS = Counter(
    "vesper_fallbacks_total",
    "Times the router fell back to the next provider",
    ["from_provider", "to_provider"],
)
