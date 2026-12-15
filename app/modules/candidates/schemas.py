"""Pydantic v2 schemas and normalization helpers for candidate profiles."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal
from urllib.parse import urlparse
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.common.pagination import PageMeta
from app.modules.candidates.models import CandidateProfileStatus, CandidateSource

_PHONE_ALLOWED_RE = re.compile(r"^\+?[0-9\s().-]{7,32}$")


def normalize_candidate_email(email: str) -> str:
    """Normalize email addresses consistently for case-insensitive org uniqueness."""
    return email.strip().lower()


def normalize_phone_number(phone: str | None) -> tuple[str | None, str | None]:
    """Validate and normalize phone string into (display_phone, normalized_phone).

    Returns (None, None) when phone is None or empty whitespace.
    Raises ValueError for invalid phone formats.
    """
    if phone is None:
        return None, None
    display = phone.strip()
    if not display:
        return None, None
    if not _PHONE_ALLOWED_RE.fullmatch(display):
        raise ValueError(
            "Phone number must contain 7-15 digits and only digits, "
            "spaces, +, -, ., or parentheses."
        )
    has_plus = display.startswith("+")
    digits = re.sub(r"\D", "", display)
    if not (7 <= len(digits) <= 15):
        raise ValueError("Phone number must contain between 7 and 15 digits.")
    normalized = f"+{digits}" if has_plus else digits
    return display, normalized


def _clean_str_list(values: list[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in values:
        item = raw.strip()
        if not item:
            continue
        key = item.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(item)
    return cleaned


def _validate_http_url(url: str | None) -> str | None:
    if url is None:
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError("URL must be a valid http:// or https:// address.")
    return cleaned


class CandidateCreate(BaseModel):
    """Validated payload for creating a reusable organization-scoped candidate profile."""

    model_config = ConfigDict(extra="forbid")

    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    phone_number: str | None = Field(default=None, max_length=32)
    current_location: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    headline: str | None = Field(default=None, max_length=250)
    current_title: str | None = Field(default=None, max_length=160)
    current_employer: str | None = Field(default=None, max_length=160)
    total_experience_months: int | None = Field(default=None, ge=0, le=960)
    highest_education: str | None = Field(default=None, max_length=160)
    primary_skills: list[str] = Field(default_factory=list, max_length=100)
    secondary_skills: list[str] = Field(default_factory=list, max_length=100)
    certifications: list[str] = Field(default_factory=list, max_length=100)
    portfolio_url: str | None = Field(default=None, max_length=500)
    linkedin_url: str | None = Field(default=None, max_length=500)
    github_url: str | None = Field(default=None, max_length=500)
    source: CandidateSource = CandidateSource.MANUAL_ENTRY

    @field_validator("first_name", "last_name")
    @classmethod
    def strip_required_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Name cannot be blank.")
        return cleaned

    @field_validator("email")
    @classmethod
    def normalize_email_field(cls, value: EmailStr) -> str:
        return normalize_candidate_email(str(value))

    @field_validator("phone_number")
    @classmethod
    def validate_phone(cls, value: str | None) -> str | None:
        display, _ = normalize_phone_number(value)
        return display

    @field_validator(
        "current_location",
        "city",
        "state",
        "country",
        "headline",
        "current_title",
        "current_employer",
        "highest_education",
    )
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("primary_skills", "secondary_skills", "certifications")
    @classmethod
    def normalize_skill_lists(cls, value: list[str]) -> list[str]:
        return _clean_str_list(value)

    @field_validator("portfolio_url", "linkedin_url", "github_url")
    @classmethod
    def validate_urls(cls, value: str | None) -> str | None:
        return _validate_http_url(value)


class CandidateUpdate(BaseModel):
    """Partial update payload for a candidate profile."""

    model_config = ConfigDict(extra="forbid")

    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    email: EmailStr | None = None
    phone_number: str | None = Field(default=None, max_length=32)
    current_location: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    headline: str | None = Field(default=None, max_length=250)
    current_title: str | None = Field(default=None, max_length=160)
    current_employer: str | None = Field(default=None, max_length=160)
    total_experience_months: int | None = Field(default=None, ge=0, le=960)
    highest_education: str | None = Field(default=None, max_length=160)
    primary_skills: list[str] | None = Field(default=None, max_length=100)
    secondary_skills: list[str] | None = Field(default=None, max_length=100)
    certifications: list[str] | None = Field(default=None, max_length=100)
    portfolio_url: str | None = Field(default=None, max_length=500)
    linkedin_url: str | None = Field(default=None, max_length=500)
    github_url: str | None = Field(default=None, max_length=500)
    source: CandidateSource | None = None

    @field_validator("first_name", "last_name")
    @classmethod
    def strip_optional_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Name cannot be blank.")
        return cleaned

    @field_validator("email")
    @classmethod
    def normalize_email_field(cls, value: EmailStr | None) -> str | None:
        if value is None:
            return None
        return normalize_candidate_email(str(value))

    @field_validator("phone_number")
    @classmethod
    def validate_phone(cls, value: str | None) -> str | None:
        display, _ = normalize_phone_number(value)
        return display

    @field_validator(
        "current_location",
        "city",
        "state",
        "country",
        "headline",
        "current_title",
        "current_employer",
        "highest_education",
    )
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("primary_skills", "secondary_skills", "certifications")
    @classmethod
    def normalize_skill_lists(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return _clean_str_list(value)

    @field_validator("portfolio_url", "linkedin_url", "github_url")
    @classmethod
    def validate_urls(cls, value: str | None) -> str | None:
        return _validate_http_url(value)


class CandidateRead(BaseModel):
    """Serialized candidate profile representation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    first_name: str
    last_name: str
    email: str
    phone_number: str | None
    normalized_phone: str | None
    current_location: str | None
    city: str | None
    state: str | None
    country: str | None
    headline: str | None
    current_title: str | None
    current_employer: str | None
    total_experience_months: int | None
    highest_education: str | None
    primary_skills: list[str]
    secondary_skills: list[str]
    certifications: list[str]
    portfolio_url: str | None
    linkedin_url: str | None
    github_url: str | None
    source: CandidateSource
    profile_status: CandidateProfileStatus
    deleted_at: datetime | None
    anonymized_at: datetime | None
    created_by_user_id: UUID | None
    created_at: datetime
    updated_at: datetime
    potential_phone_duplicate: bool = False


class CandidateListResponse(BaseModel):
    """Paginated candidate listing envelope."""

    items: list[CandidateRead]
    meta: PageMeta


class CandidateDuplicateCheckResponse(BaseModel):
    """Same-organization duplicate review response for authorized recruiters/admins."""

    organization_id: UUID
    email_matches: list[CandidateRead]
    phone_matches: list[CandidateRead]
    has_exact_email_duplicate: bool
    has_potential_phone_duplicate: bool


class CandidateDeleteResponse(BaseModel):
    """Result of candidate soft-deletion or controlled anonymization."""

    candidate_id: UUID
    organization_id: UUID
    action: Literal["soft_deleted", "anonymized"]
    profile_status: CandidateProfileStatus
    retained_applications_count: int
    message: str


class CandidateStatusTransitionSummary(BaseModel):
    """Compact status transition entry inside a candidate history timeline."""

    id: UUID
    previous_status: str | None
    new_status: str
    changed_by_user_id: UUID | None
    changed_at: datetime
    reason: str
    comment: str | None
    is_reopen: bool


class CandidateApplicationHistoryItem(BaseModel):
    """Application and transition history for a candidate inside the organization."""

    application_id: UUID
    reference_number: str
    job_id: UUID
    job_code: str | None
    job_title: str | None
    status: str
    source: str
    applied_at: datetime
    last_status_changed_at: datetime
    status_history: list[CandidateStatusTransitionSummary]


class CandidateHistoryResponse(BaseModel):
    """Complete candidate profile and recruitment timeline within an organization."""

    candidate: CandidateRead
    applications: list[CandidateApplicationHistoryItem]
