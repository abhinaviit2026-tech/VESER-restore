from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.enums import RequestStatus
from app.db.models.usage import UsageRecord


class UsageRepository:
    def __init__(self, session: AsyncSession):
        self._s = session

    async def add(self, **fields) -> UsageRecord:
        rec = UsageRecord(**fields)
        self._s.add(rec)
        await self._s.flush()
        return rec

    async def count_today(self, user_id: uuid.UUID) -> int:
        start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0,
                                                    microsecond=0)
        stmt = select(func.count()).select_from(UsageRecord).where(
            UsageRecord.user_id == user_id,
            UsageRecord.created_at >= start,
            UsageRecord.status == RequestStatus.success,
        )
        return int((await self._s.execute(stmt)).scalar_one())

    async def list_for_user(self, user_id: uuid.UUID, limit: int = 50) -> list[UsageRecord]:
        stmt = (select(UsageRecord).where(UsageRecord.user_id == user_id)
                .order_by(UsageRecord.created_at.desc()).limit(limit))
        return list((await self._s.execute(stmt)).scalars().all())

    async def totals_for_user(self, user_id: uuid.UUID, days: int = 30) -> dict:
        since = datetime.now(timezone.utc) - timedelta(days=days)
        stmt = select(
            func.coalesce(func.sum(UsageRecord.total_tokens), 0),
            func.coalesce(func.sum(UsageRecord.cost_usd), 0),
            func.count(),
        ).where(UsageRecord.user_id == user_id, UsageRecord.created_at >= since)
        tokens, cost, count = (await self._s.execute(stmt)).one()
        return {"tokens": int(tokens), "cost_usd": float(cost), "requests": int(count)}
