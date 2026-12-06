from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.common import Message

Mode = Literal["auto", "fast", "cheap", "best", "offline"]


class ChatCompletionRequest(BaseModel):
    messages: list[Message] = Field(min_length=1)
    # Either pick a mode (router decides the model) or pin an explicit model.
    mode: Mode = "auto"
    model: Optional[str] = None
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens: Optional[int] = Field(default=None, ge=1, le=200_000)
    top_p: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    stop: Optional[list[str]] = None
    tools: Optional[list[dict[str, Any]]] = None
    stream: bool = False


class RoutingInfo(BaseModel):
    mode: str
    task: str
    reason: str
    provider: str
    model: str
    fallbacks: list[str] = []
    attempts: int = 1


class UsageInfo(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_usd: float
    latency_ms: float


class ChatCompletionResponse(BaseModel):
    id: str
    object: str = "chat.completion"
    content: str
    finish_reason: str
    routing: RoutingInfo
    usage: UsageInfo


class EmbeddingRequest(BaseModel):
    input: list[str] | str
    mode: Mode = "auto"
    model: Optional[str] = None


class EmbeddingResponse(BaseModel):
    model: str
    provider: str
    vectors: list[list[float]]
    dimensions: int
