"""Typed domain exceptions for external email provider integrations."""

from __future__ import annotations

from app.core.exceptions import AppError, BadRequestError, ErrorCode


class EmailIntegrationError(AppError):
    """Base error raised when an external email provider integration fails."""

    def __init__(
        self,
        message: str = "External email integration error.",
        *,
        status_code: int = 502,
        error_code: ErrorCode = ErrorCode.DEPENDENCY_UNAVAILABLE,
        internal_message: str | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status_code,
            error_code=error_code,
            internal_message=internal_message,
        )


class OAuthConfigurationError(EmailIntegrationError):
    """Raised when required OAuth client configuration is missing."""

    def __init__(self, provider: str) -> None:
        super().__init__(
            message=f"OAuth configuration for '{provider}' is not configured on this server.",
            status_code=503,
            error_code=ErrorCode.CONFIGURATION_ERROR,
        )


class OAuthExchangeError(BadRequestError):
    """Raised when OAuth authorization code exchange or state validation fails."""

    def __init__(
        self,
        message: str = "OAuth authorization exchange failed.",
        *,
        internal_message: str | None = None,
    ) -> None:
        super().__init__(
            message=message,
            internal_message=internal_message,
        )


class TokenRefreshError(EmailIntegrationError):
    """Raised when an OAuth refresh token is expired, revoked, or rejected."""

    def __init__(self, message: str = "Email account authorization has expired.") -> None:
        super().__init__(
            message=message,
            status_code=401,
            error_code=ErrorCode.UNAUTHORIZED,
        )


class ProviderRateLimitError(EmailIntegrationError):
    """Raised when Gmail or Microsoft Graph throttles API calls."""

    def __init__(self, provider: str, retry_after_seconds: int = 60) -> None:
        super().__init__(
            message=f"External email provider '{provider}' rate limit exceeded.",
            status_code=429,
            error_code=ErrorCode.RATE_LIMITED,
            internal_message=f"retry_after={retry_after_seconds}",
        )
        self.retry_after_seconds = retry_after_seconds
