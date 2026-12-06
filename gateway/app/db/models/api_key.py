from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import GUID, Base, TimestampMixin, new_uuid

if TYPE_CHECKING:
    from app.db.models.user import User


class ApiKey(Base, TimestampMixin):
    """A VESPER API key. The plaintext token is never stored — only its peppered
    HMAC hash, an indexed prefix for lookup, and the last 4 chars for display."""

    __tablename__ = "api_keys"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )

    name: Mapped[str] = mapped_column(String(120), default="default", nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    last4: Mapped[str] = mapped_column(String(4), nullable=False)

    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # When rotated, points at the replacement key (audit trail).
    rotated_to: Mapped[Optional[uuid.UUID]] = mapped_column(GUID)

    user: Mapped["User"] = relationship(back_populates="api_keys")

    @property
    def masked(self) -> str:
        return f"{self.key_prefix}…{self.last4}"
