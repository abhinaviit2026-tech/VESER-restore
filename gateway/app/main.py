"""
Application factory + lifespan.

Constructs the process-wide singletons once (registry, stats tracker, router,
cache, rate limiter, subscription + inference services), stashes them on
`app.state` for the dependency layer, wires middleware/CORS/exception handlers,
and mounts the routers. Run with: `uvicorn app.main:app`.
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import ORJSONResponse

from app.core.config import settings
from app.core.errors import install_exception_handlers
from app.core.logging import configure_logging, get_logger
from app.middleware.request_context import RequestContextMiddleware
from app.providers.registry import ProviderRegistry
from app.router.policy import load_policy
from app.router.router import ModelRouter
from app.services.cache import build_cache
from app.services.circuit_breaker import ProviderStatsTracker
from app.services.inference import InferenceService
from app.services.rate_limiter import build_rate_limiter
from app.services.subscription_service import SubscriptionService

log = get_logger("main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()

    registry = ProviderRegistry()
    stats = ProviderStatsTracker()
    policy = load_policy()
    router = ModelRouter(registry, stats=stats, policy=policy)
    cache = build_cache()
    rate_limiter = build_rate_limiter()
    subscriptions = SubscriptionService(registry)
    inference = InferenceService(registry, stats)

    app.state.registry = registry
    app.state.stats = stats
    app.state.router = router
    app.state.cache = cache
    app.state.rate_limiter = rate_limiter
    app.state.subscriptions = subscriptions
    app.state.inference = inference

    configured = [a.name for a in registry.available()]
    log.info("gateway_started", providers_configured=configured,
             environment=settings.environment)
    try:
        yield
    finally:
        await registry.aclose()
        await cache.close()
        log.info("gateway_stopped")


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        default_response_class=ORJSONResponse,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "X-Response-Time-ms"],
    )
    app.add_middleware(RequestContextMiddleware)
    install_exception_handlers(app)

    # Routers
    from app.api.routes import (
        auth,
        chat,
        embeddings,
        keys,
        observability,
        usage,
    )
    for module in (auth, keys, chat, embeddings, usage, observability):
        app.include_router(module.router)

    return app


app = create_app()
