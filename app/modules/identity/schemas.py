"""Identity schemas."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class UserPublicRead(BaseModel):
    """Sanitized user profile representation (never includes password_hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    first_name: str
    last_name: str
    phone_number: str | None
    status: str
    email_verified_at: datetime | None
    last_login_at: datetime | None
    created_at: datetime
