"""Provider-neutral schemas for external email OAuth and message synchronization."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class OAuthTokenBundle(BaseModel):
    """Validated OAuth token and mailbox identity bundle returned after code exchange/refresh."""

    access_token: str = Field(min_length=1)
    refresh_token: str | None = None
    expires_at: datetime | None = None
    scopes: list[str] = Field(default_factory=list)
    email_address: str | None = None
    display_name: str | None = None
    subject_id: str | None = None


class ExternalAttachmentMeta(BaseModel):
    """Provider-neutral attachment descriptor attached to an inbound email."""

    provider_attachment_id: str = Field(min_length=1, max_length=256)
    filename: str = Field(min_length=1, max_length=255)
    content_type: str = Field(default="application/octet-stream", max_length=255)
    size_bytes: int = Field(ge=0)
    is_inline: bool = False


class ExternalEmailMessage(BaseModel):
    """Provider-neutral representation of a fetched inbound email message."""

    provider_message_id: str = Field(min_length=1, max_length=256)
    provider_thread_id: str | None = Field(default=None, max_length=256)
    internet_message_id: str | None = Field(default=None, max_length=512)
    sender_email: str = Field(min_length=1, max_length=320)
    sender_name: str | None = Field(default=None, max_length=200)
    recipient_emails: list[str] = Field(default_factory=list)
    subject: str = Field(default="", max_length=500)
    body_preview: str | None = None
    received_at: datetime
    attachments: list[ExternalAttachmentMeta] = Field(default_factory=list)
    raw_headers_subset: dict[str, Any] = Field(default_factory=dict)


class ExternalAttachmentContent(BaseModel):
    """Downloaded attachment binary content."""

    provider_attachment_id: str
    filename: str
    content_type: str
    content_bytes: bytes


class EmailSyncFetchResult(BaseModel):
    """Result batch returned by provider incremental or bounded message sync."""

    messages: list[ExternalEmailMessage] = Field(default_factory=list)
    next_cursor: str | None = None
    has_more: bool = False
