"""Configurable email filtering and resume attachment candidate identification."""

from __future__ import annotations

from pathlib import PurePosixPath

from app.integrations.email.schemas import ExternalAttachmentMeta, ExternalEmailMessage
from app.modules.email_ingestion.schemas import EmailFilterRules

RESUME_ALLOWED_EXTENSIONS: frozenset[str] = frozenset(
    {".pdf", ".docx", ".doc", ".txt", ".rtf"}
)

NON_RESUME_INLINE_EXTENSIONS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".svg", ".ico", ".webp", ".ics", ".vcf"}
)

RESUME_MIME_HINTS: frozenset[str] = frozenset(
    {
        "application/pdf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/msword",
        "text/plain",
        "application/rtf",
        "text/rtf",
    }
)


def classify_attachment_candidate(
    attachment: ExternalAttachmentMeta,
    rules: EmailFilterRules,
    *,
    default_max_size_bytes: int,
) -> tuple[bool, str | None]:
    """Return (is_resume_candidate, skip_reason) for an inbound email attachment."""
    ext = PurePosixPath(attachment.filename.strip()).suffix.lower()
    mime = attachment.content_type.split(";", 1)[0].strip().lower()

    if rules.ignore_inline_attachments and attachment.is_inline:
        return False, "inline_attachment_ignored"

    if ext in NON_RESUME_INLINE_EXTENSIONS or mime.startswith("image/"):
        return False, "non_resume_media_attachment"

    max_size = rules.max_attachment_size_bytes or default_max_size_bytes
    if attachment.size_bytes > max_size:
        return False, "attachment_exceeds_max_size"

    if ext in RESUME_ALLOWED_EXTENSIONS:
        return True, None

    if not ext and mime in RESUME_MIME_HINTS:
        return True, None

    return False, f"unsupported_attachment_extension:{ext or mime}"


def evaluate_email_filters(
    message: ExternalEmailMessage,
    rules: EmailFilterRules,
    *,
    default_max_size_bytes: int,
) -> tuple[bool, str | None]:
    """Evaluate configured ingestion rules and return (should_ingest, filter_reason)."""
    if rules.allowed_sender_domains:
        _, _, sender_domain = message.sender_email.lower().partition("@")
        if sender_domain not in rules.allowed_sender_domains:
            return False, "sender_domain_not_allowed"

    subject_lower = message.subject.lower()
    if rules.exclude_subject_keywords and any(
        kw.lower() in subject_lower for kw in rules.exclude_subject_keywords
    ):
        return False, "excluded_subject_keyword"

    if rules.subject_keywords and not any(
        kw.lower() in subject_lower for kw in rules.subject_keywords
    ):
        return False, "missing_required_subject_keyword"

    if rules.require_resume_attachment:
        has_candidate = any(
            classify_attachment_candidate(
                att, rules, default_max_size_bytes=default_max_size_bytes
            )[0]
            for att in message.attachments
        )
        if not has_candidate:
            return False, "no_resume_attachment_found"

    return True, None
