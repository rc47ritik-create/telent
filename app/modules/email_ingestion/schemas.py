"""Pydantic v2 schemas for email accounts, filter rules, sync logs, and ingested emails."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.common.pagination import PageMeta
from app.modules.email_ingestion.models import (
    AttachmentProcessingStatus,
    EmailAccountProvider,
    EmailAccountStatus,
    EmailSyncStatus,
    EmailSyncTrigger,
    IngestedEmailStatus,
)


class EmailFilterRules(BaseModel):
    """Configurable per-account ingestion filtering and default job routing rules."""

    model_config = ConfigDict(extra="forbid")

    allowed_sender_domains: list[str] = Field(default_factory=list, max_length=50)
    subject_keywords: list[str] = Field(default_factory=list, max_length=50)
    exclude_subject_keywords: list[str] = Field(default_factory=list, max_length=50)
    default_job_id: UUID | None = None
    max_attachment_size_bytes: int | None = Field(default=None, ge=1024, le=52_428_800)
    require_resume_attachment: bool = True
    ignore_inline_attachments: bool = True

    @field_validator("allowed_sender_domains")
    @classmethod
    def normalize_domains(cls, value: list[str]) -> list[str]:
        return [d.strip().lower().lstrip("@") for d in value if d.strip()]

    @field_validator("subject_keywords", "exclude_subject_keywords")
    @classmethod
    def normalize_keywords(cls, value: list[str]) -> list[str]:
        return [k.strip() for k in value if k.strip()]


class EmailOAuthConnectRequest(BaseModel):
    """Payload to initiate OAuth 2.0 consent flow for Gmail or Microsoft Outlook."""

    model_config = ConfigDict(extra="forbid")

    provider: EmailAccountProvider
    sync_interval_minutes: int = Field(default=15, ge=1, le=1440)
    filter_rules: EmailFilterRules = Field(default_factory=EmailFilterRules)


class EmailOAuthConnectResponse(BaseModel):
    """OAuth authorization redirect URL and CSRF state metadata."""

    provider: EmailAccountProvider
    authorization_url: str
    state: str
    expires_in_seconds: int


class EmailAccountUpdate(BaseModel):
    """Mutable configuration updates for a connected recruitment email account."""

    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, max_length=200)
    sync_interval_minutes: int | None = Field(default=None, ge=1, le=1440)
    auto_sync_enabled: bool | None = None
    filter_rules: EmailFilterRules | None = None


class EmailAccountRead(BaseModel):
    """Safe serialized representation of a connected email account (no encrypted secrets)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    connected_by_user_id: UUID | None
    provider: EmailAccountProvider
    email_address: str
    display_name: str | None
    status: EmailAccountStatus
    scopes: list[str]
    token_expires_at: datetime | None
    has_refresh_token: bool = False
    webhook_subscription_id: str | None
    webhook_expires_at: datetime | None
    sync_cursor: str | None
    last_synced_at: datetime | None
    last_sync_status: str | None
    last_error: str | None
    sync_interval_minutes: int
    auto_sync_enabled: bool
    filter_rules: EmailFilterRules
    disconnected_at: datetime | None
    created_at: datetime
    updated_at: datetime


class EmailOAuthCallbackResponse(BaseModel):
    """Result of OAuth callback verification and encrypted credential storage."""

    account: EmailAccountRead
    message: str


class EmailAccountListResponse(BaseModel):
    """Paginated list of connected email accounts within an organization."""

    items: list[EmailAccountRead]
    meta: PageMeta


class EmailSyncHistoryRead(BaseModel):
    """Diagnostic record of an email synchronization execution."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    email_account_id: UUID
    trigger_type: EmailSyncTrigger
    status: EmailSyncStatus
    started_at: datetime
    completed_at: datetime | None
    messages_fetched: int
    messages_processed: int
    attachments_extracted: int
    duplicates_skipped: int
    error_message: str | None
    correlation_id: str | None


class EmailSyncTriggerResponse(BaseModel):
    """Response returned after running a manual or webhook-triggered sync."""

    sync_history: EmailSyncHistoryRead
    created_resume_document_ids: list[UUID] = Field(default_factory=list)


class EmailSyncHistoryListResponse(BaseModel):
    """Paginated sync history listing."""

    items: list[EmailSyncHistoryRead]
    meta: PageMeta


class EmailAttachmentRead(BaseModel):
    """Serialized attachment record linked to an ingested email."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    ingested_email_id: UUID
    provider_attachment_id: str
    filename: str
    content_type: str
    size_bytes: int
    checksum_sha256: str | None
    is_inline: bool
    is_resume_candidate: bool
    processing_status: AttachmentProcessingStatus
    skip_reason: str | None
    resume_document_id: UUID | None
    created_at: datetime


class IngestedEmailRead(BaseModel):
    """Serialized ingested email record with extracted attachment descriptors."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    email_account_id: UUID
    sync_history_id: UUID | None
    provider: EmailAccountProvider
    provider_message_id: str
    provider_thread_id: str | None
    internet_message_id: str | None
    sender_email: str
    sender_name: str | None
    recipient_emails: list[str]
    subject: str
    body_preview: str | None
    received_at: datetime
    status: IngestedEmailStatus
    filter_reason: str | None
    attachments_count: int
    processed_at: datetime | None
    error_message: str | None
    created_at: datetime
    attachments: list[EmailAttachmentRead] = Field(default_factory=list)


class IngestedEmailListResponse(BaseModel):
    """Paginated ingested email listing."""

    items: list[IngestedEmailRead]
    meta: PageMeta


class EmailWebhookAckResponse(BaseModel):
    """Acknowledgement returned to provider webhook endpoints."""

    accepted: bool
    processed_accounts: int = 0
    detail: str
