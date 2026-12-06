from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class CreateKeyRequest(BaseModel):
    name: str = Field(default="default", max_length=120)
    expires_in_days: Optional[int] = Field(default=None, ge=1, le=3650)


class KeyResponse(BaseModel):
    id: str
    name: str
    masked: str
    last4: str
    created_at: datetime
    expires_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    last_used_at: Optional[datetime] = None


class CreatedKeyResponse(KeyResponse):
    # Plaintext is returned exactly once, at creation/rotation.
    api_key: str
