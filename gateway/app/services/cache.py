"""
Response cache with a Redis backend and a transparent in-memory fallback.

When `REDIS_URL` is set we use it (so cache + rate-limits are shared across
workers); otherwise an in-process TTL dict keeps the gateway fully runnable with
zero infrastructure. Both satisfy the same async `CacheBackend` interface.
"""
from __future__ import annotations

import hashlib
import time
from typing import Optional, Protocol

import orjson

from app.core.config import settings
from app.providers.types import ChatRequest


class CacheBackend(Protocol):
    async def get(self, key: str) -> Optional[str]: ...
    async def set(self, key: str, value: str, ttl: int) -> None: ...
    async def ping(self) -> bool: ...
    async def close(self) -> None: ...


class InMemoryCache:
    def __init__(self) -> None:
        self._d: dict[str, tuple[float, str]] = {}

    async def get(self, key: str) -> Optional[str]:
        item = self._d.get(key)
        if not item:
            return None
        expires, value = item
        if expires < time.time():
            self._d.pop(key, None)
            return None
        return value

    async def set(self, key: str, value: str, ttl: int) -> None:
        self._d[key] = (time.time() + ttl, value)

    async def ping(self) -> bool:
        return True

    async def close(self) -> None:
        self._d.clear()


class RedisCache:
    def __init__(self, url: str) -> None:
        import redis.asyncio as redis
        self._r = redis.from_url(url, encoding="utf-8", decode_responses=True)

    async def get(self, key: str) -> Optional[str]:
        return await self._r.get(key)

    async def set(self, key: str, value: str, ttl: int) -> None:
        await self._r.set(key, value, ex=ttl)

    async def ping(self) -> bool:
        try:
            return bool(await self._r.ping())
        except Exception:
            return False

    async def close(self) -> None:
        await self._r.aclose()


def build_cache() -> CacheBackend:
    if settings.redis_url:
        return RedisCache(settings.redis_url)
    return InMemoryCache()


def cache_key(req: ChatRequest, provider: str, model: str) -> str:
    """Stable key over the semantic inputs that affect the output."""
    payload = {
        "p": provider, "m": model, "t": req.temperature,
        "mx": req.max_tokens, "tp": req.top_p, "stop": req.stop,
        "msgs": [(m.role, m.content) for m in req.messages],
    }
    digest = hashlib.sha256(orjson.dumps(payload, option=orjson.OPT_SORT_KEYS)).hexdigest()
    return f"vsp:cache:{digest}"
