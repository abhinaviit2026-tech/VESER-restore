"""
Provider-neutral data types.

Every adapter speaks these types, so the router, API layer and usage tracker
never need provider-specific knowledge. Requests/results are deliberately small
dataclasses (not SQLAlchemy/Pydantic) to keep the provider layer dependency-free.
"""
from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any, Literal, Optional


class Capability(str, enum.Enum):
    chat = "chat"
    stream = "stream"
    vision = "vision"
    embeddings = "embeddings"
    tools = "tools"
    web_search = "web_search"


Role = Literal["system", "user", "assistant", "tool"]


@dataclass
class ChatMessage:
    role: Role
    content: str
    # Optional image refs (URLs or data: URIs) for vision requests.
    images: list[str] = field(default_factory=list)


@dataclass
class ChatRequest:
    messages: list[ChatMessage]
    model: Optional[str] = None          # resolved by the router if None
    temperature: float = 0.7
    max_tokens: Optional[int] = None
    top_p: Optional[float] = None
    stop: Optional[list[str]] = None
    tools: Optional[list[dict[str, Any]]] = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def is_deterministic(self) -> bool:
        return self.temperature == 0 and not self.tools


@dataclass
class EmbeddingRequest:
    inputs: list[str]
    model: Optional[str] = None


@dataclass
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass
class CompletionResult:
    text: str
    model: str
    provider: str
    usage: TokenUsage = field(default_factory=TokenUsage)
    finish_reason: str = "stop"
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class EmbeddingResult:
    vectors: list[list[float]]
    model: str
    provider: str
    usage: TokenUsage = field(default_factory=TokenUsage)


@dataclass
class StreamChunk:
    """One streamed delta. The final chunk carries `done=True` and may include
    usage once the provider reports it."""
    delta: str = ""
    done: bool = False
    usage: Optional[TokenUsage] = None


@dataclass
class HealthStatus:
    healthy: bool
    detail: str = ""
    models: list[str] = field(default_factory=list)
