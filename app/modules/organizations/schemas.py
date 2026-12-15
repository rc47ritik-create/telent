"""Organization and membership Pydantic schemas."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.modules.organizations.models import MembershipStatus, OrganizationStatus


class OrganizationCreate(BaseModel):
    """Create a new tenant organization (platform_admin only)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=200)
    slug: str = Field(min_length=2, max_length=100, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9\-]{1,98}$")


class OrganizationUpdate(BaseModel):
    """Update organization profile fields."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=200)
    status: OrganizationStatus | None = None


class OrganizationRead(BaseModel):
    """Serialized organization representation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    status: str
    created_at: datetime
    updated_at: datetime


class MemberInviteRequest(BaseModel):
    """Add an existing user or provision a staff user into an organization."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    temporary_password: str | None = Field(default=None, min_length=10, max_length=128)
    role_name: str = Field(default="recruiter", min_length=2, max_length=64)


class MembershipStatusUpdate(BaseModel):
    """Update an organization member's membership status."""

    model_config = ConfigDict(extra="forbid")

    membership_status: MembershipStatus


class OrganizationMemberRead(BaseModel):
    """Organization member summary."""

    user_id: UUID
    email: str
    first_name: str
    last_name: str
    user_status: str
    membership_id: UUID
    organization_id: UUID
    membership_status: str
    joined_at: datetime | None
    roles: list[str] = Field(default_factory=list)
