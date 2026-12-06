"""Human auth plane: register, login (JWT), and current-user introspection."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import CurrentUserDep, get_auth_service
from app.schemas.auth import (
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from app.services.auth_service import AuthService

router = APIRouter(prefix="/v1/auth", tags=["auth"])


@router.post("/register", response_model=TokenResponse, status_code=201)
async def register(
    body: RegisterRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> TokenResponse:
    user = await auth.register(body.email, body.password)
    return TokenResponse(access_token=auth.issue_token(user))


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
) -> TokenResponse:
    user = await auth.authenticate(body.email, body.password)
    return TokenResponse(access_token=auth.issue_token(user))


@router.get("/me", response_model=UserResponse)
async def me(user: CurrentUserDep) -> UserResponse:
    return UserResponse(
        id=str(user.id), email=user.email,
        plan=user.subscription.plan.value if user.subscription else "free",
        is_admin=user.is_admin,
    )
