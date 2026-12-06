"""
Chat completions — the gateway's primary inference endpoint.

Pipeline (matches the architecture diagram):
  auth (API key) → subscription/feature gate → quota → rate limit → route →
  cache → execute-with-fallback → usage/billing → response.

Supports JSON responses and SSE streaming. For streams the usage row is written
in a *fresh* DB session inside the generator, because the request-scoped session
is already committed/closed by the time tokens finish flushing to the client.
"""
from __future__ import annotations

import time
import uuid
from typing import Annotated

import orjson
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.api.deps import (
    get_cache,
    get_inference,
    get_principal,
    get_rate_limiter,
    get_router,
    get_subscriptions,
    get_usage_repo,
)
from app.core.config import settings
from app.core.errors import AllProvidersFailedError
from app.db.models.enums import RequestStatus
from app.db.session import SessionLocal
from app.providers.types import Capability, ChatMessage, ChatRequest
from app.repositories.usage import UsageRepository
from app.repositories.users import UserRepository
from app.router.router import ModelRouter
from app.schemas.chat import (
    ChatCompletionRequest,
    ChatCompletionResponse,
    RoutingInfo,
    UsageInfo,
)
from app.services.cache import CacheBackend, cache_key
from app.services.inference import InferenceService
from app.services.key_service import Principal
from app.services.subscription_service import SubscriptionService
from app.services.usage_service import UsageService

router = APIRouter(prefix="/v1/chat", tags=["chat"])


def _to_chat_request(body: ChatCompletionRequest) -> ChatRequest:
    return ChatRequest(
        messages=[ChatMessage(role=m.role, content=m.content, images=m.images)
                  for m in body.messages],
        model=body.model,
        temperature=body.temperature,
        max_tokens=body.max_tokens,
        top_p=body.top_p,
        stop=body.stop,
        tools=body.tools,
    )


def _required_capability(body: ChatCompletionRequest) -> Capability:
    if any(m.images for m in body.messages):
        return Capability.vision
    return Capability.chat


async def _gate(body, principal, subscriptions, rate_limiter, usage_repo):
    """Shared pre-flight: feature + quota + rate-limit checks. Returns the plan."""
    sub = principal.user.subscription
    plan = subscriptions.plan_for(sub)
    if body.stream:
        subscriptions.check_feature(sub, "stream")
    if any(m.images for m in body.messages):
        subscriptions.check_feature(sub, "vision")
    await subscriptions.check_quota(sub, usage_repo)
    result = await rate_limiter.hit(f"user:{principal.user.id}", plan.rpm)
    subscriptions.enforce_rate(result)
    return plan


@router.post("/completions", response_model=ChatCompletionResponse)
async def chat_completions(
    body: ChatCompletionRequest,
    principal: Annotated[Principal, Depends(get_principal)],
    router_svc: Annotated[ModelRouter, Depends(get_router)],
    inference: Annotated[InferenceService, Depends(get_inference)],
    subscriptions: Annotated[SubscriptionService, Depends(get_subscriptions)],
    rate_limiter: Annotated[object, Depends(get_rate_limiter)],
    cache: Annotated[CacheBackend, Depends(get_cache)],
    usage_repo: Annotated[UsageRepository, Depends(get_usage_repo)],
):
    sub = principal.user.subscription
    await _gate(body, principal, subscriptions, rate_limiter, usage_repo)

    req = _to_chat_request(body)
    allowed = subscriptions.allowed_providers(sub)
    plan_route = router_svc.route(
        req, mode=body.mode, allowed_providers=allowed,
        required_capability=_required_capability(body))
    if plan_route.is_empty:
        raise AllProvidersFailedError(
            "No eligible provider for this request under your plan/mode.")

    if body.stream:
        return _stream_response(
            req, plan_route, principal, inference, router_svc)

    # ── Cache lookup (deterministic requests only) ───────────────────────────────
    top = plan_route.chain[0]
    ckey = cache_key(req, top.provider, top.model)
    if settings.cache_enabled and req.is_deterministic:
        cached = await cache.get(ckey)
        if cached:
            payload = orjson.loads(cached)
            payload["routing"]["reason"] += " (cache hit)"
            return ChatCompletionResponse(**payload)

    # ── Execute with fallback ────────────────────────────────────────────────────
    outcome = await inference.complete(req, plan_route.chain)
    res = outcome.result
    adapter = router_svc._registry.get(res.provider)  # cost lookup
    cost = adapter.cost(res.model, res.usage.prompt_tokens,
                        res.usage.completion_tokens) if adapter else 0.0

    usage_svc = UsageService(usage_repo)
    await usage_svc.record(
        sub=sub, api_key_id=principal.api_key.id, provider=res.provider,
        model=res.model, task=plan_route.classification.task, mode=body.mode,
        usage=res.usage, latency_ms=outcome.latency_ms, cost_usd=cost,
        status=RequestStatus.success)

    response = ChatCompletionResponse(
        id=f"vsp_{uuid.uuid4().hex}",
        content=res.text,
        finish_reason=res.finish_reason,
        routing=RoutingInfo(
            mode=body.mode, task=plan_route.classification.task,
            reason=plan_route.classification.reason,
            provider=res.provider, model=res.model,
            fallbacks=[f"{c.provider}:{c.model}" for c in plan_route.chain[1:]],
            attempts=outcome.attempts),
        usage=UsageInfo(
            prompt_tokens=res.usage.prompt_tokens,
            completion_tokens=res.usage.completion_tokens,
            total_tokens=res.usage.total_tokens,
            cost_usd=cost, latency_ms=round(outcome.latency_ms, 1)),
    )

    if settings.cache_enabled and req.is_deterministic:
        await cache.set(ckey, orjson.dumps(response.model_dump()).decode(),
                        settings.cache_ttl_s)
    return response


def _stream_response(req, plan_route, principal, inference, router_svc):
    """SSE generator. Emits a `routing` event, token deltas, then `[DONE]`, and
    writes the usage row from a fresh session once the stream completes."""
    task = plan_route.classification.task
    user_id = principal.user.id
    api_key_id = principal.api_key.id

    async def gen():
        t0 = time.perf_counter()
        chosen_provider = chosen_model = ""
        prompt_tokens = completion_tokens = 0
        text_len = 0
        meta = {"mode": req_mode, "task": task,
                "candidates": [f"{c.provider}:{c.model}" for c in plan_route.chain]}
        yield _sse("routing", meta)
        try:
            async for chunk, cand in inference.stream(req, plan_route.chain):
                chosen_provider, chosen_model = cand.provider, cand.model
                if chunk.delta:
                    text_len += len(chunk.delta)
                    yield _sse("delta", {"content": chunk.delta})
                if chunk.usage:
                    prompt_tokens = chunk.usage.prompt_tokens or prompt_tokens
                    completion_tokens = chunk.usage.completion_tokens or completion_tokens
        except AllProvidersFailedError as e:
            yield _sse("error", {"code": e.code, "message": e.message})
            return

        latency_ms = (time.perf_counter() - t0) * 1000
        if not completion_tokens:
            completion_tokens = max(1, text_len // 4)
        adapter = router_svc._registry.get(chosen_provider)
        cost = adapter.cost(chosen_model, prompt_tokens, completion_tokens) if adapter else 0.0
        yield _sse("done", {"provider": chosen_provider, "model": chosen_model,
                            "prompt_tokens": prompt_tokens,
                            "completion_tokens": completion_tokens,
                            "cost_usd": cost, "latency_ms": round(latency_ms, 1)})
        yield "data: [DONE]\n\n"

        await _record_stream_usage(
            user_id=user_id, api_key_id=api_key_id, provider=chosen_provider,
            model=chosen_model, task=task, mode=req_mode,
            prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
            latency_ms=latency_ms, cost=cost)

    req_mode = plan_route.mode
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {orjson.dumps(data).decode()}\n\n"


async def _record_stream_usage(*, user_id, api_key_id, provider, model, task,
                               mode, prompt_tokens, completion_tokens, latency_ms,
                               cost) -> None:
    """Bill a completed stream using its own short-lived session."""
    from app.providers.types import TokenUsage
    if not provider:
        return
    async with SessionLocal() as session:
        try:
            users = UserRepository(session)
            user = await users.get_by_id(user_id)
            if not user or not user.subscription:
                return
            usage_svc = UsageService(UsageRepository(session))
            await usage_svc.record(
                sub=user.subscription, api_key_id=api_key_id, provider=provider,
                model=model, task=task, mode=mode,
                usage=TokenUsage(prompt_tokens=prompt_tokens,
                                 completion_tokens=completion_tokens),
                latency_ms=latency_ms, cost_usd=cost,
                status=RequestStatus.success)
            await session.commit()
        except Exception:
            await session.rollback()
            raise
