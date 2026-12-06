from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models.subscription import Subscription
from app.db.models.user import User


class UserRepository:
    def __init__(self, session: AsyncSession):
        self._s = session

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        stmt = (select(User).where(User.id == user_id)
                .options(selectinload(User.subscription)))
        return (await self._s.execute(stmt)).scalar_one_or_none()

    async def get_by_email(self, email: str) -> User | None:
        stmt = (select(User).where(User.email == email.lower())
                .options(selectinload(User.subscription)))
        return (await self._s.execute(stmt)).scalar_one_or_none()

    async def create(self, *, email: str, password_hash: str,
                     is_admin: bool = False) -> User:
        user = User(email=email.lower(), password_hash=password_hash, is_admin=is_admin)
        self._s.add(user)
        await self._s.flush()
        return user
