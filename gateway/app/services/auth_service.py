"""
Human auth plane — registration + login issuing JWTs. New users get a default
Free subscription provisioned atomically.
"""
from __future__ import annotations

from app.core.errors import AuthenticationError, ValidationError_
from app.core.security import (
    create_access_token,
    hash_password,
    verify_password,
)
from app.db.models.enums import PlanTier, SubscriptionStatus
from app.db.models.subscription import Subscription
from app.db.models.user import User
from app.repositories.users import UserRepository


class AuthService:
    def __init__(self, users: UserRepository):
        self._users = users

    async def register(self, email: str, password: str,
                       plan: PlanTier = PlanTier.free) -> User:
        if "@" not in email or len(password) < 8:
            raise ValidationError_(
                "A valid email and an 8+ character password are required.")
        if await self._users.get_by_email(email):
            raise ValidationError_("An account with this email already exists.")
        user = await self._users.create(
            email=email, password_hash=hash_password(password))
        user.subscription = Subscription(
            plan=plan, status=SubscriptionStatus.active)
        return user

    async def authenticate(self, email: str, password: str) -> User:
        user = await self._users.get_by_email(email)
        if not user or not verify_password(password, user.password_hash):
            raise AuthenticationError("Invalid email or password.")
        if not user.is_active:
            raise AuthenticationError("Account is disabled.")
        return user

    @staticmethod
    def issue_token(user: User) -> str:
        return create_access_token(str(user.id),
                                   extra={"email": user.email, "admin": user.is_admin})
