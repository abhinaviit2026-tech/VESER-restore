"""
FastAPI dependency wiring — the composition root.

Two kinds of dependencies:
  • process singletons (registry, router, stats, cache, rate limiter,
    subscription + inference services) — created once in the lifespan and read
    off `app.state`;
  • request-scoped services (repositories and the services that need the DB
    session) — built per request from `get_session`.

Auth resolves a principal two ways: a VESPER API key (`vsp_…`, for inference) or
a JWT bearer (for the human dashboard plane).
"""
from __future__ import annotations

from typing import Annotated, Optional

from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AuthenticationError
from app.core.security import decode_token
from app.db.models.user import User
from app.db.session import get_session
from app.providers.registry import ProviderRegistry
from app.repositories.api_keys import ApiKeyRepository
from app.repositories.stats import StatsRepository
from app.repositories.usage import UsageRepository
from app.repositories.users import UserRepository
from app.router.router import ModelRouter
from app.services.auth_service import AuthService
from app.services.cache import CacheBackend
from app.services.circuit_breaker import ProviderStatsTracker
from app.services.inference import InferenceService
from app.services.key_service import KeyService, Principal
from app.services.subscription_service import SubscriptionService
from app.services.usage_service import UsageService

SessionDep = Annotated[AsyncSession, Depends(get_session)]


# ── process singletons (from app.state) ──────────────────────────────────────────
def get_registry(request: Request) -> ProviderRegistry:
    return request.app.state.registry


def get_router(request: Request) -> ModelRouter:
    return request.app.state.router


def get_stats(request: Request) -> ProviderStatsTracker:
    return request.app.state.stats


def get_cache(request: Request) -> CacheBackend:
    return request.app.state.cache


def get_rate_limiter(request: Request):
    return request.app.state.rate_limiter


def get_subscriptions(request: Request) -> SubscriptionService:
    return request.app.state.subscriptions


def get_inference(request: Request) -> InferenceService:
    return request.app.state.inference


# ── request-scoped repositories / services ───────────────────────────────────────
def get_user_repo(session: SessionDep) -> UserRepository:
    return UserRepository(session)


def get_key_repo(session: SessionDep) -> ApiKeyRepository:
    return ApiKeyRepository(session)


def get_usage_repo(session: SessionDep) -> UsageRepository:
    return UsageRepository(session)


def get_stats_repo(session: SessionDep) -> StatsRepository:
    return StatsRepository(session)


def get_auth_service(
    users: Annotated[UserRepository, Depends(get_user_repo)],
) -> AuthService:
    return AuthService(users)


def get_key_service(
    keys: Annotated[ApiKeyRepository, Depends(get_key_repo)],
    users: Annotated[UserRepository, Depends(get_user_repo)],
) -> KeyService:
    return KeyService(keys, users)


def get_usage_service(
    usage_repo: Annotated[UsageRepository, Depends(get_usage_repo)],
) -> UsageService:
    return UsageService(usage_repo)


# ── auth: API-key principal (inference plane) ────────────────────────────────────
def _extract_token(authorization: Optional[str], x_api_key: Optional[str]) -> str:
    if x_api_key:
        return x_api_key.strip()
    if authorization:
        parts = authorization.split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return parts[1].strip()
        return authorization.strip()
    raise AuthenticationError("Missing credentials. Provide an 'Authorization: "
                              "Bearer vsp_…' header or 'X-API-Key'.")


async def get_principal(
    key_service: Annotated[KeyService, Depends(get_key_service)],
    authorization: Annotated[Optional[str], Header()] = None,
    x_api_key: Annotated[Optional[str], Header(alias="X-API-Key")] = None,
) -> Principal:
    token = _extract_token(authorization, x_api_key)
    if not token.startswith(settings.api_key_prefix):
        raise AuthenticationError("Expected a VESPER API key (vsp_…) for this "
                                  "endpoint.")
    return await key_service.authenticate(token)


# ── auth: JWT user (dashboard plane) ─────────────────────────────────────────────
async def get_current_user(
    users: Annotated[UserRepository, Depends(get_user_repo)],
    authorization: Annotated[Optional[str], Header()] = None,
) -> User:
    if not authorization:
        raise AuthenticationError("Missing bearer token.")
    token = authorization.split(" ", 1)[-1].strip()
    try:
        payload = decode_token(token)
    except Exception:
        raise AuthenticationError("Invalid or expired token.")
    import uuid
    user = await users.get_by_id(uuid.UUID(payload["sub"]))
    if not user or not user.is_active:
        raise AuthenticationError("Account not found or disabled.")
    return user


PrincipalDep = Annotated[Principal, Depends(get_principal)]
CurrentUserDep = Annotated[User, Depends(get_current_user)]
