"""
Typed application errors + FastAPI exception handlers.

Every error carries an HTTP status and a stable machine `code` so clients can
branch on `code` rather than parsing messages. Handlers render a uniform JSON
envelope: {"error": {"code", "message", "details"}}.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import ORJSONResponse


class GatewayError(Exception):
    """Base for all expected, client-facing errors."""

    status_code: int = 500
    code: str = "internal_error"

    def __init__(self, message: str, *, details: Optional[Any] = None,
                 code: Optional[str] = None, status_code: Optional[int] = None):
        super().__init__(message)
        self.message = message
        self.details = details
        if code:
            self.code = code
        if status_code:
            self.status_code = status_code


class AuthenticationError(GatewayError):
    status_code = 401
    code = "authentication_failed"


class PermissionError_(GatewayError):
    status_code = 403
    code = "permission_denied"


class RateLimitError(GatewayError):
    status_code = 429
    code = "rate_limited"


class QuotaExceededError(GatewayError):
    status_code = 402
    code = "quota_exceeded"


class NotFoundError(GatewayError):
    status_code = 404
    code = "not_found"


class ValidationError_(GatewayError):
    status_code = 422
    code = "validation_error"


class CapabilityNotSupported(GatewayError):
    """Raised by an adapter that does not implement a requested capability."""
    status_code = 400
    code = "capability_not_supported"


class ProviderError(GatewayError):
    """A provider call failed (network, 5xx, bad response). Triggers fallback."""
    status_code = 502
    code = "provider_error"

    def __init__(self, message: str, *, provider: str = "", retryable: bool = True,
                 **kw):
        super().__init__(message, **kw)
        self.provider = provider
        self.retryable = retryable


class AllProvidersFailedError(GatewayError):
    status_code = 503
    code = "all_providers_failed"


def _envelope(code: str, message: str, details: Any = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details}}


def install_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(GatewayError)
    async def _gateway(_req: Request, exc: GatewayError):
        return ORJSONResponse(
            status_code=exc.status_code,
            content=_envelope(exc.code, exc.message, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_req: Request, exc: RequestValidationError):
        # exc.errors() can embed raw bytes (the offending body) which orjson
        # cannot serialize — coerce everything to JSON-safe first.
        import orjson

        safe = orjson.loads(orjson.dumps(
            exc.errors(),
            default=lambda o: o.decode("utf-8", "replace")
            if isinstance(o, (bytes, bytearray)) else str(o),
        ))
        return ORJSONResponse(
            status_code=422,
            content=_envelope("validation_error", "Request validation failed", safe),
        )

    @app.exception_handler(Exception)
    async def _unhandled(_req: Request, exc: Exception):
        return ORJSONResponse(
            status_code=500,
            content=_envelope("internal_error", str(exc) or "Internal server error"),
        )
