from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import BigInteger, DateTime, Enum, Float, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import GUID, Base, TimestampMixin, new_uuid
from app.db.models.enums import CircuitState


class ProviderStat(Base, TimestampMixin):
    """Persisted health/quality stats per (provider, model). The router reads
    these to re-rank candidates; the circuit breaker mirrors its state here so it
    survives restarts and is visible on /v1/providers/status."""

    __tablename__ = "provider_stats"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=new_uuid)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)

    success_count: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    failure_count: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    ewma_latency_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    circuit_state: Mapped[CircuitState] = mapped_column(
        Enum(CircuitState, native_enum=False, length=20),
        default=CircuitState.closed, nullable=False,
    )
    consecutive_failures: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    opened_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    last_ok_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("provider", "model", name="uq_provider_model"),
    )

    @property
    def total(self) -> int:
        return self.success_count + self.failure_count

    @property
    def success_rate(self) -> float:
        return self.success_count / self.total if self.total else 1.0
