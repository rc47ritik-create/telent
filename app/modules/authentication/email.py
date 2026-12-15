"""Email provider interface and development capture adapter."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol, runtime_checkable

from app.core.config import EmailProviderType, Settings
from app.core.exceptions import DependencyUnavailableError


class EmailDeliveryError(DependencyUnavailableError):
    """Raised when transactional email delivery fails or is unconfigured."""

    def __init__(self, message: str = "Unable to deliver email at this time.") -> None:
        super().__init__(message=message)


@dataclass(frozen=True, slots=True)
class CapturedEmail:
    """Captured email payload for local development and automated testing."""

    to_email: str
    subject: str
    template_name: str
    token: str
    created_at: datetime = field(default_factory=lambda: datetime.now(tz=UTC))


@runtime_checkable
class EmailProviderProtocol(Protocol):
    """Abstract email delivery provider contract."""

    async def send_verification_email(self, *, to_email: str, token: str) -> None:
        """Send an email verification token."""
        ...

    async def send_password_reset_email(self, *, to_email: str, token: str) -> None:
        """Send a password reset token."""
        ...


class DevCaptureEmailProvider:
    """In-memory email capture adapter strictly restricted to development/test."""

    def __init__(self, settings: Settings) -> None:
        if settings.is_production:
            raise RuntimeError("DevCaptureEmailProvider is forbidden in production.")
        self._captured: list[CapturedEmail] = []

    @property
    def captured(self) -> list[CapturedEmail]:
        """Return captured messages for test assertions."""
        return list(self._captured)

    def clear(self) -> None:
        """Clear captured messages."""
        self._captured.clear()

    async def send_verification_email(self, *, to_email: str, token: str) -> None:
        self._captured.append(
            CapturedEmail(
                to_email=to_email,
                subject="Verify your TalentPulse account",
                template_name="verify_email",
                token=token,
            )
        )

    async def send_password_reset_email(self, *, to_email: str, token: str) -> None:
        self._captured.append(
            CapturedEmail(
                to_email=to_email,
                subject="Reset your TalentPulse password",
                template_name="reset_password",
                token=token,
            )
        )


class DisabledEmailProvider:
    """Fail-honest provider when no production mail transport is configured."""

    async def send_verification_email(self, *, to_email: str, token: str) -> None:
        _ = (to_email, token)
        raise EmailDeliveryError("Email delivery provider is not configured.")

    async def send_password_reset_email(self, *, to_email: str, token: str) -> None:
        _ = (to_email, token)
        raise EmailDeliveryError("Email delivery provider is not configured.")


def build_email_provider(settings: Settings) -> EmailProviderProtocol:
    """Construct the configured email provider."""
    provider_type = settings.effective_email_provider
    if provider_type == EmailProviderType.DEV_CAPTURE:
        return DevCaptureEmailProvider(settings)
    return DisabledEmailProvider()
