from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.db.models.api_key import ApiKey


class ApiKeyRepository:
    def __init__(self, session: AsyncSession):
        self._s = session

    async def get_by_prefix(self, prefix: str) -> list[ApiKey]:
        """All live (non-revoked) keys sharing a prefix. Lookup handle for auth;
        the caller does a constant-time hash compare to pick the match."""
        stmt = select(ApiKey).where(
            ApiKey.key_prefix == prefix, ApiKey.revoked_at.is_(None))
        return list((await self._s.execute(stmt)).scalars().all())

    async def get_by_id(self, key_id: uuid.UUID) -> ApiKey | None:
        return await self._s.get(ApiKey, key_id)

    async def list_for_user(self, user_id: uuid.UUID) -> list[ApiKey]:
        stmt = (select(ApiKey).where(ApiKey.user_id == user_id)
                .order_by(ApiKey.created_at.desc()))
        return list((await self._s.execute(stmt)).scalars().all())

    async def create(self, *, user_id: uuid.UUID, name: str, key_prefix: str,
                     key_hash: str, last4: str, expires_at=None) -> ApiKey:
        key = ApiKey(user_id=user_id, name=name, key_prefix=key_prefix,
                     key_hash=key_hash, last4=last4, expires_at=expires_at)
        self._s.add(key)
        await self._s.flush()
        return key

    async def touch_last_used(self, key: ApiKey) -> None:
        key.last_used_at = utcnow()

    async def revoke(self, key: ApiKey, rotated_to: uuid.UUID | None = None) -> None:
        key.revoked_at = utcnow()
        key.rotated_to = rotated_to
