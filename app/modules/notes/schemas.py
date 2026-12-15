"""Pydantic v2 schemas for internal recruitment notes."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.common.pagination import PageMeta


class NoteCreate(BaseModel):
    """Payload for creating an internal recruitment note."""

    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=10000)

    @field_validator("content")
    @classmethod
    def normalize_content(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Note content cannot be blank.")
        return cleaned


class NoteUpdate(BaseModel):
    """Payload for editing an internal recruitment note."""

    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=10000)

    @field_validator("content")
    @classmethod
    def normalize_content(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Note content cannot be blank.")
        return cleaned


class RecruitmentNoteRead(BaseModel):
    """Serialized private internal recruitment note."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    candidate_id: UUID | None
    application_id: UUID | None
    author_user_id: UUID | None
    content: str
    created_at: datetime
    updated_at: datetime


class NoteListResponse(BaseModel):
    """Paginated list of internal recruitment notes."""

    items: list[RecruitmentNoteRead]
    meta: PageMeta
