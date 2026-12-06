from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy import BigInteger, Enum, Float, ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import GUID, Base, TimestampMixin, new_uuid
from app.db.models.enums import RequestStatus


class UsageRecord(Base, TimestampMixin):
    """One row per billable inference attempt — the source of truth for usage,
    cost analytics and per-day rate-limit counting."""

    __tablename__ = "usage_records"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    api_key_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID, ForeignKey("api_keys.id", ondelete="SET NULL")
    )

    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    task: Mapped[str] = mapped_column(String(40), default="chat", nullable=False)
    mode: Mapped[str] = mapped_column(String(20), default="auto", nullable=False)

    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)

    latency_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Numeric(12, 8), default=0, nullable=False)
    status: Mapped[RequestStatus] = mapped_column(
        Enum(RequestStatus, native_enum=False, length=20),
        default=RequestStatus.success, nullable=False,
    )

    __table_args__ = (
        Index("ix_usage_user_created", "user_id", "created_at"),
    )
