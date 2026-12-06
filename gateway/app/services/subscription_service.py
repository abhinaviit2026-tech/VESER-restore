"""
Subscription/plan logic — loads `plans.yaml` and enforces quotas.

Separates the *policy* (limits, allowed providers, features — in YAML) from the
*state* (a user's Subscription row + today's usage). Quota checks raise typed
errors the API layer turns into 402/403/429.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import yaml

from app.core.config import settings
from app.core.errors import PermissionError_, QuotaExceededError, RateLimitError
from app.db.models.enums import PlanTier
from app.db.models.subscription import Subscription
from app.providers.registry import ProviderRegistry
from app.repositories.usage import UsageRepository
from app.services.rate_limiter import RateLimitResult


@dataclass(frozen=True)
class Plan:
    tier: PlanTier
    display_name: str
    daily_requests: Optional[int]
    monthly_tokens: Optional[int]
    rpm: int
    monthly_credits_usd: float
    providers: tuple[str, ...]
    features: frozenset[str] = field(default_factory=frozenset)

    def allows_provider(self, provider: str, all_providers: list[str]) -> bool:
        if "*" in self.providers:
            return True
        return provider in self.providers

    def allowed_provider_set(self, all_providers: list[str]) -> set[str]:
        if "*" in self.providers:
            return set(all_providers)
        return set(self.providers)

    def has_feature(self, feature: str) -> bool:
        return feature in self.features


class SubscriptionService:
    def __init__(self, registry: ProviderRegistry, plans_path: str | None = None):
        self._registry = registry
        self._plans = self._load(plans_path or settings.plans_config_path)

    @staticmethod
    def _load(path: str) -> dict[PlanTier, Plan]:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        plans: dict[PlanTier, Plan] = {}
        for name, spec in raw["plans"].items():
            tier = PlanTier(name)
            plans[tier] = Plan(
                tier=tier,
                display_name=spec.get("display_name", name.title()),
                daily_requests=spec.get("daily_requests"),
                monthly_tokens=spec.get("monthly_tokens"),
                rpm=int(spec.get("rpm", 10)),
                monthly_credits_usd=float(spec.get("monthly_credits_usd", 0)),
                providers=tuple(spec.get("providers", [])),
                features=frozenset(spec.get("features", [])),
            )
        return plans

    def plan_for(self, sub: Subscription) -> Plan:
        return self._plans[sub.plan]

    def all_plans(self) -> dict[PlanTier, Plan]:
        return dict(self._plans)

    def allowed_providers(self, sub: Subscription) -> set[str]:
        return self.plan_for(sub).allowed_provider_set(self._registry.names())

    # ── enforcement ─────────────────────────────────────────────────────────────
    def check_provider(self, sub: Subscription, provider: str) -> None:
        plan = self.plan_for(sub)
        if not plan.allows_provider(provider, self._registry.names()):
            raise PermissionError_(
                f"Your {plan.display_name} plan cannot use provider '{provider}'.")

    def check_feature(self, sub: Subscription, feature: str) -> None:
        plan = self.plan_for(sub)
        if not plan.has_feature(feature):
            raise PermissionError_(
                f"Your {plan.display_name} plan does not include '{feature}'.")

    async def check_quota(self, sub: Subscription, usage_repo: UsageRepository) -> None:
        plan = self.plan_for(sub)
        self._roll_period(sub)
        if (plan.monthly_tokens is not None
                and sub.monthly_tokens_used >= plan.monthly_tokens):
            raise QuotaExceededError(
                f"Monthly token limit ({plan.monthly_tokens}) reached.")
        if plan.daily_requests is not None:
            used_today = await usage_repo.count_today(sub.user_id)
            if used_today >= plan.daily_requests:
                raise QuotaExceededError(
                    f"Daily request limit ({plan.daily_requests}) reached.")

    @staticmethod
    def enforce_rate(result: RateLimitResult) -> None:
        if not result.allowed:
            raise RateLimitError(
                "Rate limit exceeded. Slow down.",
                details={"retry_after_seconds": round(result.retry_after, 2)})

    @staticmethod
    def _roll_period(sub: Subscription) -> None:
        """Reset the monthly counter when the billing month rolls over."""
        now = datetime.now(timezone.utc)
        start = sub.period_start
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        if (now.year, now.month) != (start.year, start.month):
            sub.monthly_tokens_used = 0
            sub.period_start = now
