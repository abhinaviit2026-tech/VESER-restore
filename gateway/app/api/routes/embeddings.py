"""Embeddings endpoint — same auth/quota/billing path, embeddings-only routing."""
from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import (
    get_inference,
    get_principal,
    get_rate_limiter,
    get_registry,
    get_router,
    get_subscriptions,
    get_usage_repo,
)
from app.core.errors import AllProvidersFailedError, ProviderError
from app.db.models.enums import RequestStatus
from app.providers.registry import ProviderRegistry
from app.providers.types import Capability, EmbeddingRequest as ProviderEmbeddingRequest, TokenUsage
from app.repositories.usage import UsageRepository
from app.router.router import ModelRouter
from app.schemas.chat import EmbeddingRequest, EmbeddingResponse
from app.services.key_service import Principal
from app.services.subscription_service import SubscriptionService
from app.services.usage_service import UsageService

router = APIRouter(prefix="/v1", tags=["embeddings"])


@router.post("/embeddings", response_model=EmbeddingResponse)
async def create_embeddings(
    body: EmbeddingRequest,
    principal: Annotated[Principal, Depends(get_principal)],
    router_svc: Annotated[ModelRouter, Depends(get_router)],
    registry: Annotated[ProviderRegistry, Depends(get_registry)],
    subscriptions: Annotated[SubscriptionService, Depends(get_subscriptions)],
    rate_limiter: Annotated[object, Depends(get_rate_limiter)],
    usage_repo: Annotated[UsageRepository, Depends(get_usage_repo)],
    _inference: Annotated[object, Depends(get_inference)],
):
    sub = principal.user.subscription
    plan = subscriptions.plan_for(sub)
    subscriptions.check_feature(sub, "embeddings")
    await subscriptions.check_quota(sub, usage_repo)
    rl = await rate_limiter.hit(f"user:{principal.user.id}", plan.rpm)
    subscriptions.enforce_rate(rl)

    inputs = [body.input] if isinstance(body.input, str) else list(body.input)
    allowed = subscriptions.allowed_providers(sub)

    # Build the embeddings fallback chain from policy, filtered to capable+allowed.
    candidates = router_svc.policy.candidates("embeddings")
    if body.model:
        candidates = [c for c in candidates if c.model == body.model] or candidates

    last_err: Exception | None = None
    for cand in candidates:
        if cand.provider not in allowed:
            continue
        adapter = registry.get(cand.provider)
        if not adapter or not adapter.is_available():
            continue
        if Capability.embeddings not in adapter.capabilities():
            continue
        try:
            result = await asyncio.wait_for(
                adapter.embeddings(ProviderEmbeddingRequest(inputs=inputs,
                                                            model=cand.model)),
                timeout=60.0)
        except (ProviderError, asyncio.TimeoutError) as e:
            last_err = e
            continue

        prompt_tokens = sum(adapter.estimate_tokens(t) for t in inputs)
        cost = adapter.cost(result.model, prompt_tokens, 0)
        await UsageService(usage_repo).record(
            sub=sub, api_key_id=principal.api_key.id, provider=result.provider,
            model=result.model, task="embeddings", mode=body.mode,
            usage=TokenUsage(prompt_tokens=prompt_tokens, completion_tokens=0),
            latency_ms=0.0, cost_usd=cost, status=RequestStatus.success)

        dims = len(result.vectors[0]) if result.vectors else 0
        return EmbeddingResponse(model=result.model, provider=result.provider,
                                 vectors=result.vectors, dimensions=dims)

    raise AllProvidersFailedError(
        "No embeddings provider available under your plan.",
        details={"last_error": str(last_err) if last_err else None})
