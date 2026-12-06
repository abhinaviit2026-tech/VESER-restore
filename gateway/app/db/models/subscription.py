from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, DateTime, Enum, ForeignKey, Numeric
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import GUID, Base, TimestampMixin, new_uuid, utcnow
from app.db.models.enums import PlanTier, SubscriptionStatus

if TYPE_CHECKING:
    from app.db.models.user import User


class Subscription(Base, TimestampMixin):
    """One per user. Tracks plan, prepaid credits and the rolling monthly token
    counter used for quota enforcement."""

    __tablename__ = "subscriptions"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )

    plan: Mapped[PlanTier] = mapped_column(
        Enum(PlanTier, native_enum=False, length=20), default=PlanTier.free, nullable=False
    )
    status: Mapped[SubscriptionStatus] = mapped_column(
        Enum(SubscriptionStatus, native_enum=False, length=20),
        default=SubscriptionStatus.active, nullable=False,
    )

    # Prepaid USD credits (Enterprise may run unmetered; see plans.yaml).
    credits: Mapped[float] = mapped_column(Numeric(12, 6), default=0, nullable=False)

    # Rolling monthly token usage; reset when `period_start` rolls over a month.
    monthly_tokens_used: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    period_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="subscription")
