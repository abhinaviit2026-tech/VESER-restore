"""Enums shared across models and schemas."""
from __future__ import annotations

import enum


class PlanTier(str, enum.Enum):
    free = "free"
    pro = "pro"
    enterprise = "enterprise"


class SubscriptionStatus(str, enum.Enum):
    active = "active"
    past_due = "past_due"
    canceled = "canceled"


class RequestStatus(str, enum.Enum):
    success = "success"
    error = "error"
    rate_limited = "rate_limited"


class CircuitState(str, enum.Enum):
    closed = "closed"      # healthy
    open = "open"          # failing, short-circuit
    half_open = "half_open"  # probing recovery
