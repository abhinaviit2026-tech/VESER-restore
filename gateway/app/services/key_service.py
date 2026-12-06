"""
VESPER API key lifecycle: create, list, revoke (delete), rotate, expire — plus
the authentication path that resolves a presented `vsp_…` token to its principal.

The plaintext token is returned ONLY by `create`/`rotate` and never persisted.
Authentication is: prefix lookup (indexed) → constant-time hash compare →
expiry/revocation checks.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.core.errors import AuthenticationError, NotFoundError
from app.core.security import (
    api_key_last4,
    api_key_prefix,
    generate_api_key,
    hash_api_key,
    verify_api_key,
)
from app.db.models.api_key import ApiKey
from app.db.models.user import User
from app.repositories.api_keys import ApiKeyRepository
from app.repositories.users import UserRepository


@dataclass
class IssuedKey:
    """Returned once at creation — carries the plaintext token to show the user."""
    record: ApiKey
    plaintext: str


@dataclass
class Principal:
    """The authenticated identity for an inference request."""
    user: User
    api_key: ApiKey


class KeyService:
    def __init__(self, keys: ApiKeyRepository, users: UserRepository):
        self._keys = keys
        self._users = users

    async def create(self, user_id: uuid.UUID, *, name: str = "default",
                     expires_in_days: int | None = None) -> IssuedKey:
        token = generate_api_key()
        expires_at = (datetime.now(timezone.utc) + timedelta(days=expires_in_days)
                      if expires_in_days else None)
        record = await self._keys.create(
            user_id=user_id, name=name,
            key_prefix=api_key_prefix(token), key_hash=hash_api_key(token),
            last4=api_key_last4(token), expires_at=expires_at)
        return IssuedKey(record=record, plaintext=token)

    async def list(self, user_id: uuid.UUID) -> list[ApiKey]:
        return await self._keys.list_for_user(user_id)

    async def revoke(self, user_id: uuid.UUID, key_id: uuid.UUID) -> None:
        key = await self._keys.get_by_id(key_id)
        if not key or key.user_id != user_id:
            raise NotFoundError("API key not found.")
        await self._keys.revoke(key)

    async def rotate(self, user_id: uuid.UUID, key_id: uuid.UUID) -> IssuedKey:
        old = await self._keys.get_by_id(key_id)
        if not old or old.user_id != user_id:
            raise NotFoundError("API key not found.")
        issued = await self.create(user_id, name=old.name)
        await self._keys.revoke(old, rotated_to=issued.record.id)
        return issued

    # ── authentication ──────────────────────────────────────────────────────────
    async def authenticate(self, token: str) -> Principal:
        if not token.startswith(api_key_prefix(token)[:4]):
            raise AuthenticationError("Malformed API key.")
        candidates = await self._keys.get_by_prefix(api_key_prefix(token))
        now = datetime.now(timezone.utc)
        for key in candidates:
            if not verify_api_key(token, key.key_hash):
                continue
            if key.revoked_at is not None:
                raise AuthenticationError("API key has been revoked.")
            if key.expires_at is not None:
                exp = key.expires_at
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=timezone.utc)
                if exp < now:
                    raise AuthenticationError("API key has expired.")
            user = await self._users.get_by_id(key.user_id)
            if not user or not user.is_active:
                raise AuthenticationError("Account is disabled.")
            await self._keys.touch_last_used(key)
            return Principal(user=user, api_key=key)
        raise AuthenticationError("Invalid API key.")
