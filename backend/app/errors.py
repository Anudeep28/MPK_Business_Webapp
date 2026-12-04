"""Typed application errors with a consistent JSON envelope."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Base class for expected application errors."""

    status_code: int = 400
    code: str = "app_error"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status_code:
            self.status_code = status_code
        self.details = details


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class ValidationError(AppError):
    status_code = 422
    code = "validation_error"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"


class UnauthorizedError(AppError):
    status_code = 401
    code = "unauthorized"


class AIUnavailableError(AppError):
    status_code = 503
    code = "ai_unavailable"


class ExternalServiceError(AppError):
    status_code = 502
    code = "external_service_error"


class SQLError(AppError):
    status_code = 400
    code = "sql_error"


class SQLGuardrailError(AppError):
    status_code = 400
    code = "sql_blocked"


class IntegrationNotConfigured(AppError):
    status_code = 409
    code = "integration_not_configured"
