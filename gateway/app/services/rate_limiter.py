"""
Sliding-window rate limiter (per-minute RPM from the subscription plan).

Redis-backed (sorted-set of request timestamps) when available so limits hold
across workers; in-memory deque fallback otherwise. Daily request and monthly
token caps are enforced separately against the DB in the subscription service —
this class handles only the short burst window.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque
from dataclasses import dataclass

from app.core.config import settings


@dataclass
class RateLimitResult:
    allowed: bool
    remaining: int
    retry_after: float = 0.0


class InMemoryRateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    async def hit(self, key: str, limit: int, window_s: float = 60.0) -> RateLimitResult:
        now = time.time()
        dq = self._hits[key]
        cutoff = now - window_s
        while dq and dq[0] < cutoff:
            dq.popleft()
        if len(dq) >= limit:
            retry = window_s - (now - dq[0])
            return RateLimitResult(False, 0, max(0.0, retry))
        dq.append(now)
        return RateLimitResult(True, limit - len(dq))


class RedisRateLimiter:
    def __init__(self, url: str) -> None:
        import redis.asyncio as redis
        self._r = redis.from_url(url, decode_responses=True)

    async def hit(self, key: str, limit: int, window_s: float = 60.0) -> RateLimitResult:
        now = time.time()
        cutoff = now - window_s
        rkey = f"vsp:rl:{key}"
        pipe = self._r.pipeline()
        pipe.zremrangebyscore(rkey, 0, cutoff)
        pipe.zcard(rkey)
        _, count = (await pipe.execute())[:2]
        if count >= limit:
            oldest = await self._r.zrange(rkey, 0, 0, withscores=True)
            retry = window_s - (now - oldest[0][1]) if oldest else window_s
            return RateLimitResult(False, 0, max(0.0, retry))
        member = f"{now}:{count}"
        pipe = self._r.pipeline()
        pipe.zadd(rkey, {member: now})
        pipe.expire(rkey, int(window_s) + 1)
        await pipe.execute()
        return RateLimitResult(True, limit - count - 1)


def build_rate_limiter():
    if settings.redis_url:
        return RedisRateLimiter(settings.redis_url)
    return InMemoryRateLimiter()
