"""ORM models for connected recruitment email accounts, sync runs, emails, and attachments."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class EmailAccountProvider(StrEnum):
    """Supported external recruitment inbox providers."""

    GMAIL = "gmail"
    MICROSOFT = "microsoft"


class EmailAccountStatus(StrEnum):
    """Lifecycle states of a connected recruitment email account."""

    PENDING_AUTH = "pending_auth"
    ACTIVE = "active"
    TOKEN_EXPIRED = "token_expired"  # noqa: S105
    ERROR = "error"
    DISCONNECTED = "disconnected"


class EmailSyncTrigger(StrEnum):
    """How an email synchronization run was initiated."""

    MANUAL = "manual"
    POLLING = "polling"
    WEBHOOK = "webhook"


class EmailSyncStatus(StrEnum):
    """Execution states of an email sync history record."""

    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"


class IngestedEmailStatus(StrEnum):
    """Processing disposition for an ingested message."""

    RECEIVED = "received"
    FILTERED_OUT = "filtered_out"
    PROCESSED = "processed"
    DUPLICATE = "duplicate"
    FAILED = "failed"


class AttachmentProcessingStatus(StrEnum):
    """Disposition of an email attachment."""

    PENDING = "pending"
    RESUME_CREATED = "resume_created"
    SKIPPED_NON_RESUME = "skipped_non_resume"
    SKIPPED_DUPLICATE = "skipped_duplicate"
    QUARANTINED = "quarantined"
    FAILED = "failed"


class EmailAccount(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Tenant-scoped connected recruitment inbox with encrypted OAuth credentials."""

    __tablename__ = "email_accounts"
    __table_args__ = (
        CheckConstraint("provider IN ('gmail', 'microsoft')", name="valid_email_account_provider"),
        CheckConstraint(
            "status IN ('pending_auth', 'active', 'token_expired', 'error', 'disconnected')",
            name="valid_email_account_status",
        ),
        CheckConstraint(
            "email_address = lower(btrim(email_address))",
            name="email_addr_normalized",
        ),
        CheckConstraint("sync_interval_minutes >= 1", name="positive_sync_interval"),
        Index(
            "uq_email_accounts_org_provider_addr_active",
            "organization_id",
            "provider",
            text("lower(email_address)"),
            unique=True,
            postgresql_where=text("disconnected_at IS NULL"),
        ),
        Index("ix_email_accounts_org_status", "organization_id", "status"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    connected_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    email_address: Mapped[str] = mapped_column(String(320), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=EmailAccountStatus.ACTIVE.value,
        server_default=text("'active'"),
    )
    scopes: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    encrypted_access_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    encrypted_refresh_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    oauth_subject_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    webhook_subscription_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    webhook_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    webhook_secret_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sync_cursor: Mapped[str | None] = mapped_column(String(512), nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sync_interval_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=15, server_default=text("15")
    )
    auto_sync_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    filter_rules: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    disconnected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EmailSyncHistory(UUIDPrimaryKeyMixin, Base):
    """Audit and diagnostic log for every email account sync run."""

    __tablename__ = "email_sync_history"
    __table_args__ = (
        CheckConstraint(
            "trigger_type IN ('manual', 'polling', 'webhook')", name="valid_sync_trigger_type"
        ),
        CheckConstraint(
            "status IN ('running', 'completed', 'partial', 'failed')", name="valid_sync_status"
        ),
        Index(
            "ix_email_sync_history_org_account_started",
            "organization_id",
            "email_account_id",
            "started_at",
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email_account_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("email_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    trigger_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=EmailSyncStatus.RUNNING.value,
        server_default=text("'running'"),
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    messages_fetched: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    messages_processed: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    attachments_extracted: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    duplicates_skipped: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    error_message: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    cursor_before: Mapped[str | None] = mapped_column(String(512), nullable=True)
    cursor_after: Mapped[str | None] = mapped_column(String(512), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)


class IngestedEmail(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Idempotent record of each inbound message inspected from a connected inbox."""

    __tablename__ = "ingested_emails"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "email_account_id",
            "provider_message_id",
            name="uq_ingested_emails_org_account_msg",
        ),
        CheckConstraint("provider IN ('gmail', 'microsoft')", name="valid_ingested_email_provider"),
        CheckConstraint(
            "status IN ('received', 'filtered_out', 'processed', 'duplicate', 'failed')",
            name="valid_ingested_email_status",
        ),
        Index(
            "ix_ingested_emails_org_account_received",
            "organization_id",
            "email_account_id",
            "received_at",
        ),
        Index("ix_ingested_emails_org_status", "organization_id", "status"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email_account_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("email_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sync_history_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("email_sync_history.id", ondelete="SET NULL"),
        nullable=True,
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_message_id: Mapped[str] = mapped_column(String(256), nullable=False)
    provider_thread_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    internet_message_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    sender_email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    sender_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    recipient_emails: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    subject: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    body_preview: Mapped[str | None] = mapped_column(Text, nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=IngestedEmailStatus.RECEIVED.value,
        server_default=text("'received'"),
    )
    filter_reason: Mapped[str | None] = mapped_column(String(250), nullable=True)
    raw_headers_subset: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    attachments_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(1000), nullable=True)


class EmailAttachment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Metadata and disposition for each attachment extracted from an ingested email."""

    __tablename__ = "email_attachments"
    __table_args__ = (
        UniqueConstraint(
            "ingested_email_id",
            "provider_attachment_id",
            name="uq_email_attachments_email_att_id",
        ),
        CheckConstraint(
            "processing_status IN ("
            "'pending', 'resume_created', 'skipped_non_resume', "
            "'skipped_duplicate', 'quarantined', 'failed'"
            ")",
            name="valid_email_attachment_status",
        ),
        Index("ix_email_attachments_org_checksum", "organization_id", "checksum_sha256"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ingested_email_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ingested_emails.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    provider_attachment_id: Mapped[str] = mapped_column(String(256), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(255), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_inline: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_resume_candidate: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    processing_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=AttachmentProcessingStatus.PENDING.value,
        server_default=text("'pending'"),
    )
    skip_reason: Mapped[str | None] = mapped_column(String(250), nullable=True)
    resume_document_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
