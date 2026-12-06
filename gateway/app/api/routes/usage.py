"""Usage + account introspection for the authenticated user (API-key plane)."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import get_principal, get_subscriptions, get_usage_repo
from app.repositories.usage import UsageRepository
from app.services.key_service import Principal
from app.services.subscription_service import SubscriptionService

router = APIRouter(prefix="/v1", tags=["usage"])


@router.get("/me")
async def whoami(
    principal: Annotated[Principal, Depends(get_principal)],
    subscriptions: Annotated[SubscriptionService, Depends(get_subscriptions)],
):
    sub = principal.user.subscription
    plan = subscriptions.plan_for(sub)
    return {
        "user_id": str(principal.user.id),
        "email": principal.user.email,
        "api_key": principal.api_key.masked,
        "plan": {
            "tier": plan.tier.value,
            "display_name": plan.display_name,
            "daily_requests": plan.daily_requests,
            "monthly_tokens": plan.monthly_tokens,
            "rpm": plan.rpm,
            "providers": sorted(subscriptions.allowed_providers(sub)),
            "features": sorted(plan.features),
        },
        "credits_usd": float(sub.credits),
        "monthly_tokens_used": sub.monthly_tokens_used,
    }


@router.get("/usage")
async def usage_history(
    principal: Annotated[Principal, Depends(get_principal)],
    usage_repo: Annotated[UsageRepository, Depends(get_usage_repo)],
    limit: int = 50,
):
    rows = await usage_repo.list_for_user(principal.user.id, limit=min(limit, 200))
    totals = await usage_repo.totals_for_user(principal.user.id)
    return {
        "totals_30d": totals,
        "records": [
            {
                "created_at": r.created_at.isoformat(),
                "provider": r.provider, "model": r.model,
                "task": r.task, "mode": r.mode,
                "prompt_tokens": r.prompt_tokens,
                "completion_tokens": r.completion_tokens,
                "total_tokens": r.total_tokens,
                "latency_ms": r.latency_ms,
                "cost_usd": float(r.cost_usd),
                "status": r.status.value,
            }
            for r in rows
        ],
    }
