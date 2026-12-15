"""Session management schemas."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class SessionRead(BaseModel):
    """Minimized session metadata exposed to the owning user."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    family_id: UUID
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    revoked_reason: str | None
    ip_prefix: str | None
    user_agent_summary: str | None
    is_current: bool = False


class SessionListResponse(BaseModel):
    """Active/recent sessions belonging to the authenticated user."""

    items: list[SessionRead]
