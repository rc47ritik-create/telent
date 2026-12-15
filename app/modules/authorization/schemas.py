"""RBAC Pydantic schemas."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class RoleRead(BaseModel):
    """Role definition with assigned permission keys."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    scope: str
    description: str
    is_system_role: bool
    organization_id: UUID | None
    permissions: list[str] = Field(default_factory=list)


class RoleAssignmentCreate(BaseModel):
    """Assign an organization-scoped role to an active member."""

    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    role_name: str = Field(min_length=2, max_length=64)


class RoleAssignmentRead(BaseModel):
    """Serialized role assignment record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    role_id: UUID
    role_name: str
    scope: str
    organization_id: UUID | None
    assigned_by: UUID | None
    created_at: datetime
