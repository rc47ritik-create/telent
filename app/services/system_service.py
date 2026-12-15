"""System metadata service returning sanitized runtime information."""

from __future__ import annotations

from app.core.config import Settings
from app.schemas.system import SystemInfoResponse


class SystemService:
    """Provides non-sensitive application metadata for diagnostics and discovery."""

    def __init__(self, *, settings: Settings) -> None:
        self._settings = settings

    def get_system_info(self) -> SystemInfoResponse:
        """Return safe version, environment, and enabled capability metadata."""
        return SystemInfoResponse(
            name=self._settings.APP_NAME,
            service=self._settings.SERVICE_NAME,
            version=self._settings.APP_VERSION,
            environment=self._settings.APP_ENV.value,
            api_prefix=self._settings.API_V1_PREFIX,
            docs_enabled=self._settings.is_docs_enabled,
            capabilities=[
                "postgresql-async",
                "pgvector",
                "redis",
                "structured-logging",
                "email-ingestion",
                "resume-processing",
            ],
        )
