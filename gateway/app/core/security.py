"""
Cryptographic primitives — kept in one place so policy is auditable.

- VESPER API keys: `vsp_<base62(32)>`. We store only an HMAC-SHA256 hash (keyed
  with a server-side pepper) plus an indexed prefix for O(1) lookup and the last
  4 chars for display. Verification is constant-time. HMAC (not argon2) is used
  here deliberately: keys are high-entropy random tokens, so a slow KDF buys
  nothing but would add latency to every inference request.
- User passwords: argon2id (slow KDF is correct — passwords are low-entropy).
- JWTs: HS256 signed with SECRET_KEY for the human/dashboard auth plane.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.core.config import settings

_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_PREFIX_LEN = 12  # chars of the token (incl. "vsp_") used as the lookup handle

_ph = PasswordHasher()


# ── API keys ──────────────────────────────────────────────────────────────────
def generate_api_key() -> str:
    body = "".join(secrets.choice(_ALPHABET) for _ in range(32))
    return f"{settings.api_key_prefix}{body}"


def hash_api_key(token: str) -> str:
    """Keyed (peppered) HMAC-SHA256 of the full token, hex-encoded."""
    return hmac.new(
        settings.api_key_pepper.encode(), token.encode(), hashlib.sha256
    ).hexdigest()


def api_key_prefix(token: str) -> str:
    return token[:_PREFIX_LEN]


def api_key_last4(token: str) -> str:
    return token[-4:]


def verify_api_key(token: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_api_key(token), stored_hash)


# ── Passwords ───────────────────────────────────────────────────────────────────
def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        return _ph.verify(stored_hash, password)
    except VerifyMismatchError:
        return False


# ── JWT ─────────────────────────────────────────────────────────────────────────
def create_access_token(subject: str, extra: dict[str, Any] | None = None) -> str:
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": subject,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_ttl_minutes),
        "type": "access",
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> dict[str, Any]:
    return jwt.decode(token, settings.secret_key, algorithms=[settings.jwt_algorithm])
