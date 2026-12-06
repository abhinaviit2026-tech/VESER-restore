"""
Test fixtures.

Points the gateway at a throwaway SQLite file (set BEFORE app modules import so
the engine binds to it), creates the schema, populates `app.state` singletons,
and yields an ASGI client. Provider calls are stubbed per-test so the suite is
fully hermetic (no network required).
"""
from __future__ import annotations

import os
import tempfile

# Must run before any `app.*` import binds the engine.
_DB_FD, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(_DB_FD)
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_DB_PATH.replace(os.sep, '/')}"
os.environ["CACHE_ENABLED"] = "true"
os.environ["SECRET_KEY"] = "test-secret"
os.environ["API_KEY_PEPPER"] = "test-pepper"
os.environ["GEMINI_API_KEY"] = "test-gemini-key"

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.db.models import Base  # noqa: E402
from app.db.session import engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.providers.registry import ProviderRegistry  # noqa: E402
from app.router.policy import load_policy  # noqa: E402
from app.router.router import ModelRouter  # noqa: E402
from app.services.cache import build_cache  # noqa: E402
from app.services.circuit_breaker import ProviderStatsTracker  # noqa: E402
from app.services.inference import InferenceService  # noqa: E402
from app.services.rate_limiter import build_rate_limiter  # noqa: E402
from app.services.subscription_service import SubscriptionService  # noqa: E402


@pytest_asyncio.fixture
async def app_ctx():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    app = create_app()
    registry = ProviderRegistry()
    stats = ProviderStatsTracker()
    app.state.registry = registry
    app.state.stats = stats
    app.state.router = ModelRouter(registry, stats=stats, policy=load_policy())
    app.state.cache = build_cache()
    app.state.rate_limiter = build_rate_limiter()
    app.state.subscriptions = SubscriptionService(registry)
    app.state.inference = InferenceService(registry, stats)
    try:
        yield app
    finally:
        await registry.aclose()
        await app.state.cache.close()


@pytest_asyncio.fixture
async def client(app_ctx):
    transport = ASGITransport(app=app_ctx)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        c.app = app_ctx  # convenience for tests that tweak app.state
        yield c
