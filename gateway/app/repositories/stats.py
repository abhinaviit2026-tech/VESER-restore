from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.db.models.provider_stats import ProviderStat


class StatsRepository:
    def __init__(self, session: AsyncSession):
        self._s = session

    async def get(self, provider: str, model: str) -> ProviderStat | None:
        stmt = select(ProviderStat).where(
            ProviderStat.provider == provider, ProviderStat.model == model)
        return (await self._s.execute(stmt)).scalar_one_or_none()

    async def get_or_create(self, provider: str, model: str) -> ProviderStat:
        row = await self.get(provider, model)
        if row is None:
            row = ProviderStat(provider=provider, model=model)
            self._s.add(row)
            await self._s.flush()
        return row

    async def all(self) -> list[ProviderStat]:
        return list((await self._s.execute(select(ProviderStat))).scalars().all())
