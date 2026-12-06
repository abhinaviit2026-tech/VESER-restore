"""
Usage metering — the single place a billable event is recorded.

Writes a UsageRecord, advances the subscription's monthly token counter, debits
credits, and updates Prometheus counters. Kept transactional with the request's
session so a failed commit never bills the user.
"""
from __future__ import annotations

import uuid

from app.core import metrics
from app.db.models.enums import RequestStatus
from app.db.models.subscription import Subscription
from app.providers.types import TokenUsage
from app.repositories.usage import UsageRepository


class UsageService:
    def __init__(self, usage_repo: UsageRepository):
        self._repo = usage_repo

    async def record(
        self,
        *,
        sub: Subscription,
        api_key_id: uuid.UUID | None,
        provider: str,
        model: str,
        task: str,
        mode: str,
        usage: TokenUsage,
        latency_ms: float,
        cost_usd: float,
        status: RequestStatus = RequestStatus.success,
    ) -> None:
        await self._repo.add(
            user_id=sub.user_id,
            api_key_id=api_key_id,
            provider=provider,
            model=model,
            task=task,
            mode=mode,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            total_tokens=usage.total_tokens,
            latency_ms=latency_ms,
            cost_usd=cost_usd,
            status=status,
        )

        if status == RequestStatus.success:
            sub.monthly_tokens_used = sub.monthly_tokens_used + usage.total_tokens
            if cost_usd:
                sub.credits = max(0.0, float(sub.credits) - cost_usd)

        # Metrics (cheap, in-process).
        metrics.PROVIDER_CALLS.labels(provider, model, status.value).inc()
        if usage.prompt_tokens:
            metrics.TOKENS.labels(provider, model, "prompt").inc(usage.prompt_tokens)
        if usage.completion_tokens:
            metrics.TOKENS.labels(provider, model, "completion").inc(usage.completion_tokens)
