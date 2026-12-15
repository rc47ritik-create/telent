"""Reusable pagination contracts for future domain endpoints."""

from __future__ import annotations

from pydantic import BaseModel, Field


class PaginationParams(BaseModel):
    """Standard bounded offset/limit pagination parameters."""

    limit: int = Field(default=25, ge=1, le=100, description="Maximum items per page.")
    offset: int = Field(default=0, ge=0, description="Zero-based item offset.")


class PageMeta(BaseModel):
    """Standard pagination metadata returned alongside collections."""

    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
    has_more: bool
