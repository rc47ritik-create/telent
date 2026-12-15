"""Create M4 email ingestion, resume processing, extraction, evidence, and review tables.

Revision ID: 20261215_0004
Revises: 20261215_0003
Create Date: 2026-12-15 11:00:00+00:00
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261215_0004"
down_revision: str | None = "20261215_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_M4_PERMISSIONS: tuple[tuple[str, str, str, str], ...] = (
    (
        "email_accounts.read",
        "email_accounts",
        "read",
        "View connected recruitment email accounts and sync status in scope.",
    ),
    (
        "email_accounts.connect",
        "email_accounts",
        "connect",
        "Initiate and complete OAuth connection for recruitment email accounts.",
    ),
    (
        "email_accounts.update",
        "email_accounts",
        "update",
        "Update email account filter rules and sync settings.",
    ),
    (
        "email_accounts.disconnect",
        "email_accounts",
        "disconnect",
        "Disconnect recruitment email accounts and revoke stored credentials.",
    ),
    (
        "email_accounts.sync",
        "email_accounts",
        "sync",
        "Trigger manual synchronization of connected recruitment email accounts.",
    ),
    (
        "email_ingestion.read",
        "email_ingestion",
        "read",
        "View ingested email logs, attachments, and sync history in scope.",
    ),
    (
        "email_ingestion.reprocess",
        "email_ingestion",
        "reprocess",
        "Reprocess failed or skipped ingested emails and attachments.",
    ),
    (
        "resumes.upload",
        "resumes",
        "upload",
        "Upload candidate resumes manually within authorized organization.",
    ),
    (
        "resumes.read",
        "resumes",
        "read",
        "View resume documents, processing statuses, and structured extractions.",
    ),
    (
        "resumes.download",
        "resumes",
        "download",
        "Download original stored resume files via authorized endpoints.",
    ),
    (
        "resumes.reprocess",
        "resumes",
        "reprocess",
        "Re-enqueue resume documents for extraction, OCR, or parsing.",
    ),
    (
        "resumes.delete",
        "resumes",
        "delete",
        "Soft-delete stored resume documents within authorized organization.",
    ),
    (
        "resume_reviews.read",
        "resume_reviews",
        "read",
        "View resume review tasks, conflicts, and extraction review queues.",
    ),
    (
        "resume_reviews.approve",
        "resume_reviews",
        "approve",
        "Approve extracted candidate data or duplicate resolution tasks.",
    ),
    (
        "resume_reviews.edit",
        "resume_reviews",
        "edit",
        "Submit manual corrections to extracted resume fields and candidate mappings.",
    ),
    (
        "resume_reviews.reject",
        "resume_reviews",
        "reject",
        "Reject invalid or non-applicable resume review tasks.",
    ),
)

_ALL_M4_PERM_KEYS: tuple[str, ...] = tuple(p[0] for p in _NEW_M4_PERMISSIONS)

_ROLE_TO_M4_PERMS: dict[str, tuple[str, ...]] = {
    "platform_admin": _ALL_M4_PERM_KEYS,
    "organization_admin": _ALL_M4_PERM_KEYS,
    "recruiter": (
        "email_accounts.read",
        "email_accounts.connect",
        "email_accounts.update",
        "email_accounts.disconnect",
        "email_accounts.sync",
        "email_ingestion.read",
        "email_ingestion.reprocess",
        "resumes.upload",
        "resumes.read",
        "resumes.download",
        "resumes.reprocess",
        "resume_reviews.read",
        "resume_reviews.approve",
        "resume_reviews.edit",
        "resume_reviews.reject",
    ),
    "hr_manager": (
        "email_accounts.read",
        "email_ingestion.read",
        "resumes.read",
        "resumes.download",
        "resume_reviews.read",
        "resume_reviews.approve",
        "resume_reviews.edit",
        "resume_reviews.reject",
    ),
}


def upgrade() -> None:
    """Create M4 email ingestion and resume processing tables and seed permissions."""
    # 1. email_accounts
    op.create_table(
        "email_accounts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("connected_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("email_address", sa.String(length=320), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=True),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'active'"), nullable=False
        ),
        sa.Column(
            "scopes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("encrypted_access_token", sa.Text(), nullable=True),
        sa.Column("encrypted_refresh_token", sa.Text(), nullable=True),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("oauth_subject_id", sa.String(length=256), nullable=True),
        sa.Column("webhook_subscription_id", sa.String(length=256), nullable=True),
        sa.Column("webhook_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("webhook_secret_hash", sa.String(length=128), nullable=True),
        sa.Column("sync_cursor", sa.String(length=512), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sync_status", sa.String(length=32), nullable=True),
        sa.Column("last_error", sa.String(length=500), nullable=True),
        sa.Column(
            "sync_interval_minutes", sa.Integer(), server_default=sa.text("15"), nullable=False
        ),
        sa.Column(
            "auto_sync_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "filter_rules",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("disconnected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "provider IN ('gmail', 'microsoft')",
            name=op.f("ck_email_accounts_valid_email_account_provider"),
        ),
        sa.CheckConstraint(
            "status IN ('pending_auth', 'active', 'token_expired', 'error', 'disconnected')",
            name=op.f("ck_email_accounts_valid_email_account_status"),
        ),
        sa.CheckConstraint(
            "email_address = lower(btrim(email_address))",
            name=op.f("ck_email_accounts_email_addr_normalized"),
        ),
        sa.CheckConstraint(
            "sync_interval_minutes >= 1",
            name=op.f("ck_email_accounts_positive_sync_interval"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_email_accounts_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["connected_by_user_id"],
            ["users.id"],
            name=op.f("fk_email_accounts_connected_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_accounts")),
    )
    op.create_index(
        op.f("ix_email_accounts_organization_id"),
        "email_accounts",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "uq_email_accounts_org_provider_addr_active",
        "email_accounts",
        ["organization_id", "provider", sa.text("lower(email_address)")],
        unique=True,
        postgresql_where=sa.text("disconnected_at IS NULL"),
    )
    op.create_index(
        "ix_email_accounts_org_status",
        "email_accounts",
        ["organization_id", "status"],
    )

    # 2. email_sync_history
    op.create_table(
        "email_sync_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("email_account_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trigger_type", sa.String(length=32), nullable=False),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'running'"), nullable=False
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("messages_fetched", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("messages_processed", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "attachments_extracted", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("duplicates_skipped", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error_message", sa.String(length=1000), nullable=True),
        sa.Column("cursor_before", sa.String(length=512), nullable=True),
        sa.Column("cursor_after", sa.String(length=512), nullable=True),
        sa.Column("correlation_id", sa.String(length=128), nullable=True),
        sa.CheckConstraint(
            "trigger_type IN ('manual', 'polling', 'webhook')",
            name=op.f("ck_email_sync_history_valid_sync_trigger_type"),
        ),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'partial', 'failed')",
            name=op.f("ck_email_sync_history_valid_sync_status"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_email_sync_history_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["email_account_id"],
            ["email_accounts.id"],
            name=op.f("fk_email_sync_history_email_account_id_email_accounts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_sync_history")),
    )
    op.create_index(
        op.f("ix_email_sync_history_organization_id"),
        "email_sync_history",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_email_sync_history_email_account_id"),
        "email_sync_history",
        ["email_account_id"],
        unique=False,
    )
    op.create_index(
        "ix_email_sync_history_org_account_started",
        "email_sync_history",
        ["organization_id", "email_account_id", "started_at"],
    )

    # 3. ingested_emails
    op.create_table(
        "ingested_emails",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("email_account_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sync_history_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("provider_message_id", sa.String(length=256), nullable=False),
        sa.Column("provider_thread_id", sa.String(length=256), nullable=True),
        sa.Column("internet_message_id", sa.String(length=512), nullable=True),
        sa.Column("sender_email", sa.String(length=320), nullable=False),
        sa.Column("sender_name", sa.String(length=200), nullable=True),
        sa.Column(
            "recipient_emails",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("subject", sa.String(length=500), nullable=False),
        sa.Column("body_preview", sa.Text(), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'received'"), nullable=False
        ),
        sa.Column("filter_reason", sa.String(length=250), nullable=True),
        sa.Column(
            "raw_headers_subset",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("attachments_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.String(length=1000), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "provider IN ('gmail', 'microsoft')",
            name=op.f("ck_ingested_emails_valid_ingested_email_provider"),
        ),
        sa.CheckConstraint(
            "status IN ('received', 'filtered_out', 'processed', 'duplicate', 'failed')",
            name=op.f("ck_ingested_emails_valid_ingested_email_status"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_ingested_emails_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["email_account_id"],
            ["email_accounts.id"],
            name=op.f("fk_ingested_emails_email_account_id_email_accounts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["sync_history_id"],
            ["email_sync_history.id"],
            name=op.f("fk_ingested_emails_sync_history_id_email_sync_history"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ingested_emails")),
        sa.UniqueConstraint(
            "organization_id",
            "email_account_id",
            "provider_message_id",
            name="uq_ingested_emails_org_account_msg",
        ),
    )
    op.create_index(
        op.f("ix_ingested_emails_organization_id"),
        "ingested_emails",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ingested_emails_email_account_id"),
        "ingested_emails",
        ["email_account_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ingested_emails_sender_email"), "ingested_emails", ["sender_email"], unique=False
    )
    op.create_index(
        "ix_ingested_emails_org_account_received",
        "ingested_emails",
        ["organization_id", "email_account_id", "received_at"],
    )
    op.create_index(
        "ix_ingested_emails_org_status", "ingested_emails", ["organization_id", "status"]
    )

    # 4. email_attachments
    op.create_table(
        "email_attachments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ingested_email_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider_attachment_id", sa.String(length=256), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=255), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=True),
        sa.Column("is_inline", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "is_resume_candidate", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "processing_status",
            sa.String(length=32),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("skip_reason", sa.String(length=250), nullable=True),
        sa.Column("resume_document_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "processing_status IN ("
            "'pending', 'resume_created', 'skipped_non_resume', "
            "'skipped_duplicate', 'quarantined', 'failed'"
            ")",
            name=op.f("ck_email_attachments_valid_email_attachment_status"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_email_attachments_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["ingested_email_id"],
            ["ingested_emails.id"],
            name=op.f("fk_email_attachments_ingested_email_id_ingested_emails"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_attachments")),
        sa.UniqueConstraint(
            "ingested_email_id",
            "provider_attachment_id",
            name="uq_email_attachments_email_att_id",
        ),
    )
    op.create_index(
        op.f("ix_email_attachments_organization_id"),
        "email_attachments",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_email_attachments_ingested_email_id"),
        "email_attachments",
        ["ingested_email_id"],
        unique=False,
    )
    op.create_index(
        "ix_email_attachments_org_checksum",
        "email_attachments",
        ["organization_id", "checksum_sha256"],
    )

    # 5. resume_documents
    op.create_table(
        "resume_documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("uploaded_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("email_account_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("ingested_email_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("email_attachment_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("target_job_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("application_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("sanitized_filename", sa.String(length=255), nullable=False),
        sa.Column("file_extension", sa.String(length=16), nullable=False),
        sa.Column("declared_mime_type", sa.String(length=255), nullable=False),
        sa.Column("detected_mime_type", sa.String(length=255), nullable=True),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_backend", sa.String(length=16), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column(
            "is_encrypted_at_rest", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "malware_scan_status",
            sa.String(length=32),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("malware_scan_detail", sa.String(length=500), nullable=True),
        sa.Column("malware_scanned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "processing_status",
            sa.String(length=32),
            server_default=sa.text("'received'"),
            nullable=False,
        ),
        sa.Column(
            "is_duplicate_file", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("duplicate_of_document_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source_type IN ('manual_upload', 'email_attachment')",
            name=op.f("ck_resume_documents_valid_resume_source_type"),
        ),
        sa.CheckConstraint(
            "storage_backend IN ('local', 's3')",
            name=op.f("ck_resume_documents_valid_resume_storage_backend"),
        ),
        sa.CheckConstraint(
            "malware_scan_status IN ('pending', 'clean', 'infected', 'quarantined', 'error')",
            name=op.f("ck_resume_documents_valid_resume_malware_status"),
        ),
        sa.CheckConstraint(
            "processing_status IN ("
            "'received', 'pending', 'file_validation', 'security_scan', "
            "'text_extraction', 'ocr_if_required', 'structured_parsing', "
            "'duplicate_check', 'candidate_reconciliation', 'job_association', "
            "'application_creation', 'completed', 'quarantined', 'unsupported_format', "
            "'invalid_file', 'extraction_failed', 'parsing_failed', 'duplicate_review', "
            "'manual_review', 'retry_pending', 'failed'"
            ")",
            name=op.f("ck_resume_documents_valid_resume_processing_status"),
        ),
        sa.CheckConstraint(
            "file_size_bytes >= 0",
            name=op.f("ck_resume_documents_non_negative_resume_size"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_resume_documents_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by_user_id"],
            ["users.id"],
            name=op.f("fk_resume_documents_uploaded_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["email_account_id"],
            ["email_accounts.id"],
            name=op.f("fk_resume_documents_email_account_id_email_accounts"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["ingested_email_id"],
            ["ingested_emails.id"],
            name=op.f("fk_resume_documents_ingested_email_id_ingested_emails"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["email_attachment_id"],
            ["email_attachments.id"],
            name=op.f("fk_resume_documents_email_attachment_id_email_attachments"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["target_job_id"],
            ["jobs.id"],
            name=op.f("fk_resume_documents_target_job_id_jobs"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name=op.f("fk_resume_documents_candidate_id_candidates"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            name=op.f("fk_resume_documents_application_id_applications"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["duplicate_of_document_id"],
            ["resume_documents.id"],
            name=op.f("fk_resume_documents_duplicate_of_document_id_resume_documents"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resume_documents")),
    )
    op.create_index(
        op.f("ix_resume_documents_organization_id"),
        "resume_documents",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "ix_resume_documents_org_checksum",
        "resume_documents",
        ["organization_id", "checksum_sha256"],
    )
    op.create_index(
        "ix_resume_documents_org_status",
        "resume_documents",
        ["organization_id", "processing_status"],
    )
    op.create_index(
        "ix_resume_documents_org_candidate",
        "resume_documents",
        ["organization_id", "candidate_id"],
    )
    op.create_index(
        "ix_resume_documents_org_job",
        "resume_documents",
        ["organization_id", "target_job_id"],
    )

    # 6. resume_processing_jobs
    op.create_table(
        "resume_processing_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("resume_document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "current_stage",
            sa.String(length=32),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'pending'"), nullable=False
        ),
        sa.Column("attempt_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default=sa.text("3"), nullable=False),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_by_worker", sa.String(length=128), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.String(length=1000), nullable=True),
        sa.Column(
            "stage_history",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("correlation_id", sa.String(length=128), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name=op.f("ck_resume_processing_jobs_non_negative_attempt_count"),
        ),
        sa.CheckConstraint(
            "max_attempts >= 1",
            name=op.f("ck_resume_processing_jobs_positive_max_attempts"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_resume_processing_jobs_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["resume_document_id"],
            ["resume_documents.id"],
            name=op.f("fk_resume_processing_jobs_resume_document_id_resume_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resume_processing_jobs")),
    )
    op.create_index(
        op.f("ix_resume_processing_jobs_organization_id"),
        "resume_processing_jobs",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_resume_processing_jobs_resume_document_id"),
        "resume_processing_jobs",
        ["resume_document_id"],
        unique=False,
    )
    op.create_index(
        "ix_resume_jobs_org_status_retry",
        "resume_processing_jobs",
        ["organization_id", "status", "next_retry_at"],
    )
    op.create_index(
        "ix_resume_jobs_doc_created",
        "resume_processing_jobs",
        ["resume_document_id", "created_at"],
    )

    # 7. resume_extractions
    op.create_table(
        "resume_extractions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("resume_document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("extraction_method", sa.String(length=32), nullable=False),
        sa.Column("parser_method", sa.String(length=32), nullable=False),
        sa.Column("parser_model", sa.String(length=128), nullable=True),
        sa.Column("detected_language", sa.String(length=32), nullable=True),
        sa.Column("page_count", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=True),
        sa.Column("text_length", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("ocr_used", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("ocr_confidence", sa.Float(), nullable=True),
        sa.Column(
            "extraction_confidence", sa.Float(), server_default=sa.text("0.0"), nullable=False
        ),
        sa.Column(
            "requires_review", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "review_reasons",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "structured_data",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "unmatched_sections",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "extracted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "extraction_method IN ("
            "'pdf_text', 'docx_xml', 'doc_converted', 'rtf_text', "
            "'plain_text', 'ocr_tesseract', 'ocr_external', 'failed'"
            ")",
            name=op.f("ck_resume_extractions_valid_extraction_method"),
        ),
        sa.CheckConstraint(
            "parser_method IN ('rule_based', 'nvidia_llm', 'hybrid')",
            name=op.f("ck_resume_extractions_valid_parser_method"),
        ),
        sa.CheckConstraint(
            "extraction_confidence >= 0.0 AND extraction_confidence <= 1.0",
            name=op.f("ck_resume_extractions_valid_extraction_confidence"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_resume_extractions_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["resume_document_id"],
            ["resume_documents.id"],
            name=op.f("fk_resume_extractions_resume_document_id_resume_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resume_extractions")),
        sa.UniqueConstraint("resume_document_id", name="uq_resume_extractions_doc_id"),
    )
    op.create_index(
        op.f("ix_resume_extractions_organization_id"),
        "resume_extractions",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "ix_resume_extractions_org_review",
        "resume_extractions",
        ["organization_id", "requires_review"],
    )

    # 8. resume_extraction_evidence
    op.create_table(
        "resume_extraction_evidence",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("resume_extraction_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("field_name", sa.String(length=100), nullable=False),
        sa.Column("extracted_value", sa.Text(), nullable=False),
        sa.Column("source_page", sa.Integer(), nullable=True),
        sa.Column("text_evidence", sa.Text(), nullable=False),
        sa.Column("extraction_method", sa.String(length=32), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column(
            "requires_review", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0",
            name=op.f("ck_resume_extraction_evidence_valid_evidence_confidence"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_resume_extraction_evidence_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["resume_extraction_id"],
            ["resume_extractions.id"],
            name=op.f("fk_resume_extraction_evidence_resume_extraction_id_resume_extractions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resume_extraction_evidence")),
    )
    op.create_index(
        op.f("ix_resume_extraction_evidence_organization_id"),
        "resume_extraction_evidence",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_resume_extraction_evidence_resume_extraction_id"),
        "resume_extraction_evidence",
        ["resume_extraction_id"],
        unique=False,
    )
    op.create_index(
        "ix_resume_evidence_extraction_field",
        "resume_extraction_evidence",
        ["resume_extraction_id", "field_name"],
    )

    # 9. candidate_profile_change_history
    op.create_table(
        "candidate_profile_change_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("resume_document_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("changed_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("change_source", sa.String(length=32), nullable=False),
        sa.Column("field_name", sa.String(length=100), nullable=False),
        sa.Column("previous_value", sa.Text(), nullable=True),
        sa.Column("new_value", sa.Text(), nullable=True),
        sa.Column(
            "was_preserved_manual_edit",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("reason", sa.String(length=300), nullable=False),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "change_source IN ('resume_ingestion', 'recruiter_review', 'manual_edit')",
            name=op.f("ck_candidate_profile_change_history_valid_candidate_change_source"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_candidate_profile_change_history_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name=op.f("fk_candidate_profile_change_history_candidate_id_candidates"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["resume_document_id"],
            ["resume_documents.id"],
            name=op.f("fk_candidate_profile_change_history_resume_document_id_resume_documents"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_user_id"],
            ["users.id"],
            name=op.f("fk_candidate_profile_change_history_changed_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_candidate_profile_change_history")),
    )
    op.create_index(
        op.f("ix_candidate_profile_change_history_organization_id"),
        "candidate_profile_change_history",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_candidate_profile_change_history_candidate_id"),
        "candidate_profile_change_history",
        ["candidate_id"],
        unique=False,
    )
    op.create_index(
        "ix_cand_change_hist_org_cand_changed",
        "candidate_profile_change_history",
        ["organization_id", "candidate_id", "changed_at"],
    )

    # 10. resume_review_tasks
    op.create_table(
        "resume_review_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("resume_document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("candidate_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("suggested_job_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("assigned_to_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reviewed_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("task_type", sa.String(length=48), nullable=False),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'pending'"), nullable=False
        ),
        sa.Column(
            "priority", sa.String(length=16), server_default=sa.text("'medium'"), nullable=False
        ),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column(
            "conflict_details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("resolution_action", sa.String(length=64), nullable=True),
        sa.Column("resolution_notes", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "task_type IN ("
            "'duplicate_conflict', 'low_confidence_extraction', 'missing_job_association', "
            "'unsupported_or_damaged_file', 'quarantined_file', 'manual_correction'"
            ")",
            name=op.f("ck_resume_review_tasks_valid_review_task_type"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'in_review', 'approved', 'rejected', 'resolved')",
            name=op.f("ck_resume_review_tasks_valid_review_task_status"),
        ),
        sa.CheckConstraint(
            "priority IN ('low', 'medium', 'high')",
            name=op.f("ck_resume_review_tasks_valid_review_task_priority"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_resume_review_tasks_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["resume_document_id"],
            ["resume_documents.id"],
            name=op.f("fk_resume_review_tasks_resume_document_id_resume_documents"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["candidates.id"],
            name=op.f("fk_resume_review_tasks_candidate_id_candidates"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["suggested_job_id"],
            ["jobs.id"],
            name=op.f("fk_resume_review_tasks_suggested_job_id_jobs"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_to_user_id"],
            ["users.id"],
            name=op.f("fk_resume_review_tasks_assigned_to_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by_user_id"],
            ["users.id"],
            name=op.f("fk_resume_review_tasks_reviewed_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resume_review_tasks")),
    )
    op.create_index(
        op.f("ix_resume_review_tasks_organization_id"),
        "resume_review_tasks",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "ix_resume_reviews_org_status_priority",
        "resume_review_tasks",
        ["organization_id", "status", "priority"],
    )
    op.create_index(
        "ix_resume_reviews_doc_id",
        "resume_review_tasks",
        ["resume_document_id"],
    )

    # 11. Seed 16 M4 permissions idempotently
    conn = op.get_bind()
    for perm_key, resource, action, description in _NEW_M4_PERMISSIONS:
        conn.execute(
            sa.text(
                "INSERT INTO permissions (id, permission_key, resource, action, description) "
                "VALUES (:pid, :pkey, :res, :act, :desc) "
                "ON CONFLICT (permission_key) DO NOTHING"
            ),
            {
                "pid": uuid.uuid4(),
                "pkey": perm_key,
                "res": resource,
                "act": action,
                "desc": description,
            },
        )

    for role_name, perm_keys in _ROLE_TO_M4_PERMS.items():
        for perm_key in perm_keys:
            conn.execute(
                sa.text(
                    "INSERT INTO role_permissions (role_id, permission_id) "
                    "SELECT r.id, p.id FROM roles r, permissions p "
                    "WHERE r.name = :role_name AND r.organization_id IS NULL "
                    "AND p.permission_key = :perm_key "
                    "ON CONFLICT (role_id, permission_id) DO NOTHING"
                ),
                {"role_name": role_name, "perm_key": perm_key},
            )


def downgrade() -> None:
    """Remove M4 permissions and drop M4 tables in reverse topological dependency order."""
    conn = op.get_bind()
    conn.execute(
        sa.text("DELETE FROM permissions WHERE permission_key = ANY(:keys)"),
        {"keys": list(_ALL_M4_PERM_KEYS)},
    )

    op.drop_table("resume_review_tasks")
    op.drop_table("candidate_profile_change_history")
    op.drop_table("resume_extraction_evidence")
    op.drop_table("resume_extractions")
    op.drop_table("resume_processing_jobs")
    op.drop_table("resume_documents")
    op.drop_table("email_attachments")
    op.drop_table("ingested_emails")
    op.drop_table("email_sync_history")
    op.drop_table("email_accounts")
