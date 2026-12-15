"""Schemas for safe system metadata endpoint."""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field


class SystemInfoResponse(BaseModel):
    """Non-sensitive application version and runtime metadata."""

    name: str
    service: str
    version: str
    environment: str
    api_prefix: str
    docs_enabled: bool
    timestamp: datetime = Field(default_factory=lambda: datetime.now(tz=UTC))
    capabilities: list[str] = Field(default_factory=list)
