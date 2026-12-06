"""
Observability + ops endpoints.

  GET  /health                  liveness (no deps touched)
  GET  /health/ready            readiness (DB ping + provider availability)
  GET  /metrics                 Prometheus exposition
  GET  /v1/providers            catalogue: configured providers, models, caps
  GET  /v1/providers/status     live health + circuit/latency stats
  POST /v1/admin/router/reload  hot-reload config.yaml (admin JWT)
"""
from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from app.api.deps import (
    CurrentUserDep,
    get_registry,
    get_router,
    get_stats,
    get_principal,
)
from app.core.config import settings
from app.core.errors import PermissionError_
from app.db.session import engine
from app.providers.registry import ProviderRegistry
from app.router.policy import reload_policy
from app.router.router import ModelRouter
from app.services.circuit_breaker import ProviderStatsTracker

router = APIRouter(tags=["observability"])


@router.get("/health")
async def health():
    return {"status": "ok", "service": settings.app_name,
            "environment": settings.environment}


@router.get("/health/ready")
async def readiness(
    registry: Annotated[ProviderRegistry, Depends(get_registry)],
):
    db_ok = True
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    providers = {a.name: a.is_available() for a in registry.all()}
    ready = db_ok and any(providers.values())
    return {"ready": ready, "database": db_ok,
            "providers_configured": providers}


@router.get("/metrics")
async def metrics():
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@router.get("/v1/providers")
async def list_providers(
    registry: Annotated[ProviderRegistry, Depends(get_registry)],
    _principal=Depends(get_principal),
):
    return {
        "providers": [
            {
                "name": a.name,
                "available": a.is_available(),
                "capabilities": sorted(c.value for c in a.capabilities()),
                "models": [
                    {"name": m.name, "context_window": m.context_window,
                     "input_cost_per_1k": m.input_cost_per_1k,
                     "output_cost_per_1k": m.output_cost_per_1k}
                    for m in a.models
                ],
            }
            for a in registry.all()
        ]
    }


@router.get("/v1/providers/status")
async def providers_status(
    registry: Annotated[ProviderRegistry, Depends(get_registry)],
    stats: Annotated[ProviderStatsTracker, Depends(get_stats)],
    _principal=Depends(get_principal),
):
    async def _probe(adapter):
        if not adapter.is_available():
            return adapter.name, {"available": False, "healthy": None, "detail": "unconfigured"}
        try:
            h = await asyncio.wait_for(adapter.health(), timeout=6.0)
            return adapter.name, {"available": True, "healthy": h.healthy,
                                  "detail": h.detail, "models": h.models}
        except Exception as e:  # noqa: BLE001 — health must never throw
            return adapter.name, {"available": True, "healthy": False, "detail": str(e)}

    probes = dict(await asyncio.gather(*(_probe(a) for a in registry.all())))
    return {"health": probes, "stats": stats.statuses()}


@router.post("/v1/admin/router/reload")
async def reload_routing(
    user: CurrentUserDep,
    router_svc: Annotated[ModelRouter, Depends(get_router)],
):
    if not user.is_admin:
        raise PermissionError_("Admin privileges required.")
    policy = reload_policy()
    router_svc.set_policy(policy)
    return {"reloaded": True,
            "tasks": sorted(policy.tasks.keys()),
            "modes": sorted(policy.modes.keys())}
