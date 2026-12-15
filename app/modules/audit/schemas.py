"""Audit log Pydantic schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AuditLogRead(BaseModel):
    """Serialized append-only audit log entry."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    actor_user_id: UUID | None
    organization_id: UUID | None
    event_type: str
    resource_type: str
    resource_id: str | None
    request_id: str | None
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class AuditLogListResponse(BaseModel):
    """Paginated audit log list."""

    items: list[AuditLogRead]
    total: int
    limit: int
    offset: int
