from __future__ import annotations

from pydantic import BaseModel


class Message(BaseModel):
    role: str = "user"
    content: str
    images: list[str] = []  # URLs or data: URIs (vision)


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: object | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail
