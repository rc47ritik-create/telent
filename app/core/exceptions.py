"""Application exception hierarchy and machine-readable error codes."""

from __future__ import annotations

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    """Stable machine-readable error identifiers."""

    BAD_REQUEST = "BAD_REQUEST"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    HTTP_ERROR = "HTTP_ERROR"
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    RATE_LIMITED = "RATE_LIMITED"
    PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
    DATABASE_ERROR = "DATABASE_ERROR"
    REDIS_ERROR = "REDIS_ERROR"
    DEPENDENCY_UNAVAILABLE = "DEPENDENCY_UNAVAILABLE"
    CONFIGURATION_ERROR = "CONFIGURATION_ERROR"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class AppError(Exception):
    """Base application error separating safe client messages from internal diagnostics."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 500,
        error_code: ErrorCode = ErrorCode.INTERNAL_ERROR,
        details: list[dict[str, Any]] | None = None,
        internal_message: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(internal_message or message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code
        self.details = details
        self.internal_message = internal_message or message
        self.headers = headers


class ConfigurationError(AppError):
    """Raised when required configuration is missing or invalid."""

    def __init__(self, message: str, *, internal_message: str | None = None) -> None:
        super().__init__(
            message=message,
            status_code=500,
            error_code=ErrorCode.CONFIGURATION_ERROR,
            internal_message=internal_message,
        )


class AuthenticationError(AppError):
    """Raised on invalid credentials, expired/revoked tokens, or unverified access."""

    def __init__(
        self,
        message: str = "Authentication credentials are invalid or expired.",
        *,
        internal_message: str | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=401,
            error_code=ErrorCode.UNAUTHORIZED,
            internal_message=internal_message,
            headers={"WWW-Authenticate": "Bearer"},
        )


class AuthorizationError(AppError):
    """Raised when an authenticated principal lacks required permissions or tenant access."""

    def __init__(
        self,
        message: str = "You do not have permission to perform this action.",
        *,
        internal_message: str | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=403,
            error_code=ErrorCode.FORBIDDEN,
            internal_message=internal_message,
        )


class BadRequestError(AppError):
    """Raised on malformed or semantically invalid client input."""

    def __init__(
        self,
        message: str = "Invalid request.",
        *,
        internal_message: str | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=400,
            error_code=ErrorCode.BAD_REQUEST,
            internal_message=internal_message,
        )


class RateLimitExceededError(AppError):
    """Raised when login, recovery, or API rate limits are exceeded."""

    def __init__(
        self,
        message: str = "Too many requests. Please try again later.",
        *,
        retry_after_seconds: int = 60,
        internal_message: str | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=429,
            error_code=ErrorCode.RATE_LIMITED,
            internal_message=internal_message,
            headers={"Retry-After": str(max(1, retry_after_seconds))},
        )


class DatabaseError(AppError):
    """Raised on database operation or session failure."""

    def __init__(
        self,
        message: str = "A database error occurred.",
        *,
        internal_message: str | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=503,
            error_code=ErrorCode.DATABASE_ERROR,
            internal_message=internal_message,
        )


class RedisConnectionError(AppError):
    """Raised when Redis is unreachable or fails within timeout."""

    def __init__(
        self,
        message: str = "Cache and coordination store is temporarily unavailable.",
        *,
        internal_message: str | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=503,
            error_code=ErrorCode.REDIS_ERROR,
            internal_message=internal_message,
        )


class DependencyUnavailableError(AppError):
    """Raised when an essential downstream service fails readiness checks."""

    def __init__(
        self,
        message: str = "A required service dependency is unavailable.",
        *,
        details: list[dict[str, Any]] | None = None,
        internal_message: str | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=503,
            error_code=ErrorCode.DEPENDENCY_UNAVAILABLE,
            details=details,
            internal_message=internal_message,
        )


class ResourceNotFoundError(AppError):
    """Raised when a requested resource does not exist."""

    def __init__(self, message: str = "Requested resource was not found.") -> None:
        super().__init__(
            message=message,
            status_code=404,
            error_code=ErrorCode.NOT_FOUND,
        )


class ConflictError(AppError):
    """Raised on uniqueness or state-transition conflicts."""

    def __init__(self, message: str = "Resource conflict detected.") -> None:
        super().__init__(
            message=message,
            status_code=409,
            error_code=ErrorCode.CONFLICT,
        )
