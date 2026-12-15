"""Domain service for OAuth inbox connections, sync runs, webhooks, and resume attachment intake."""

from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination import PageMeta
from app.core.config import Settings
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConflictError,
    ResourceNotFoundError,
)
from app.core.logging import correlation_id_ctx
from app.integrations.email.exceptions import EmailIntegrationError, TokenRefreshError
from app.integrations.email.oauth import CredentialCipher, OAuthStateManager
from app.modules.audit.service import AuditService
from app.modules.authorization.service import PrincipalContext
from app.modules.email_ingestion.deduplication import (
    classify_attachment_candidate,
    evaluate_email_filters,
)
from app.modules.email_ingestion.models import (
    AttachmentProcessingStatus,
    EmailAccount,
    EmailAccountProvider,
    EmailAccountStatus,
    EmailSyncHistory,
    EmailSyncStatus,
    EmailSyncTrigger,
    IngestedEmail,
    IngestedEmailStatus,
)
from app.modules.email_ingestion.provider_factory import EmailProviderFactory
from app.modules.email_ingestion.repository import EmailIngestionRepository
from app.modules.email_ingestion.schemas import (
    EmailAccountListResponse,
    EmailAccountRead,
    EmailAccountUpdate,
    EmailAttachmentRead,
    EmailFilterRules,
    EmailOAuthCallbackResponse,
    EmailOAuthConnectRequest,
    EmailOAuthConnectResponse,
    EmailSyncHistoryListResponse,
    EmailSyncHistoryRead,
    EmailSyncTriggerResponse,
    EmailWebhookAckResponse,
    IngestedEmailListResponse,
    IngestedEmailRead,
)

logger = logging.getLogger("app.email_ingestion")


class ResumeIntakePort(Protocol):
    """Cross-module port handing an extracted email attachment to resume_processing."""

    async def intake_email_attachment(
        self,
        session: AsyncSession,
        *,
        actor_user_id: UUID | None,
        organization_id: UUID,
        email_account_id: UUID,
        ingested_email_id: UUID,
        email_attachment_id: UUID,
        target_job_id: UUID | None,
        filename: str,
        content_type: str,
        content_bytes: bytes,
        sender_name: str | None,
        sender_email: str,
        email_subject: str,
        email_body_preview: str | None,
    ) -> tuple[UUID, bool]:
        """Store attachment as a ResumeDocument, enqueue processing, and return (doc_id, is_dup)."""
        ...


def _to_account_read(account: EmailAccount) -> EmailAccountRead:
    rules = EmailFilterRules.model_validate(account.filter_rules or {})
    return EmailAccountRead(
        id=account.id,
        organization_id=account.organization_id,
        connected_by_user_id=account.connected_by_user_id,
        provider=EmailAccountProvider(account.provider),
        email_address=account.email_address,
        display_name=account.display_name,
        status=EmailAccountStatus(account.status),
        scopes=list(account.scopes or []),
        token_expires_at=account.token_expires_at,
        has_refresh_token=bool(account.encrypted_refresh_token),
        webhook_subscription_id=account.webhook_subscription_id,
        webhook_expires_at=account.webhook_expires_at,
        sync_cursor=account.sync_cursor,
        last_synced_at=account.last_synced_at,
        last_sync_status=account.last_sync_status,
        last_error=account.last_error,
        sync_interval_minutes=account.sync_interval_minutes,
        auto_sync_enabled=account.auto_sync_enabled,
        filter_rules=rules,
        disconnected_at=account.disconnected_at,
        created_at=account.created_at,
        updated_at=account.updated_at,
    )


class EmailIngestionService:
    """Orchestrates email account OAuth lifecycle, sync execution, and attachment extraction."""

    def __init__(
        self,
        *,
        settings: Settings,
        repo: EmailIngestionRepository | None = None,
        provider_factory: EmailProviderFactory | None = None,
        state_manager: OAuthStateManager | None = None,
        cipher: CredentialCipher | None = None,
        audit_service: AuditService | None = None,
        resume_intake: ResumeIntakePort | None = None,
    ) -> None:
        self._settings = settings
        self._repo = repo or EmailIngestionRepository()
        self._providers = provider_factory or EmailProviderFactory(settings)
        self._state_mgr = state_manager or OAuthStateManager(settings)
        self._cipher = cipher or CredentialCipher(settings.effective_email_token_encryption_secret)
        self._audit = audit_service or AuditService()
        self._resume_intake = resume_intake

    def set_resume_intake_port(self, resume_intake: ResumeIntakePort) -> None:
        """Bind cross-module resume intake port at app/worker wiring time."""
        self._resume_intake = resume_intake

    async def initiate_oauth_connect(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        payload: EmailOAuthConnectRequest,
    ) -> EmailOAuthConnectResponse:
        provider = self._providers.get_provider(payload.provider)
        redirect_uri = self._providers.get_redirect_uri(payload.provider)
        state, code_challenge = await self._state_mgr.create_state(
            provider=payload.provider.value,
            organization_id=organization_id,
            user_id=actor.user_id,
            redirect_uri=redirect_uri,
            sync_interval_minutes=payload.sync_interval_minutes,
            filter_rules=payload.filter_rules.model_dump(mode="json"),
        )
        auth_url = provider.build_authorization_url(
            state=state,
            code_challenge=code_challenge,
            redirect_uri=redirect_uri,
        )
        await self._audit.record_event(
            session,
            event_type="email_account.oauth_initiated",
            resource_type="email_account",
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"provider": payload.provider.value},
        )
        return EmailOAuthConnectResponse(
            provider=payload.provider,
            authorization_url=auth_url,
            state=state,
            expires_in_seconds=self._settings.EMAIL_OAUTH_STATE_TTL_SECONDS,
        )

    async def complete_oauth_callback(
        self,
        session: AsyncSession,
        *,
        provider_enum: EmailAccountProvider,
        code: str,
        state: str,
        actor: PrincipalContext | None = None,
        expected_organization_id: UUID | None = None,
    ) -> EmailOAuthCallbackResponse:
        state_record = await self._state_mgr.consume_state(
            provider=provider_enum.value,
            signed_state=state,
        )
        if (
            expected_organization_id is not None
            and state_record.organization_id != expected_organization_id
        ):
            raise AuthorizationError("OAuth state belongs to a different organization.")

        provider = self._providers.get_provider(provider_enum)
        tokens = await provider.exchange_code(
            code=code,
            code_verifier=state_record.code_verifier,
            redirect_uri=state_record.redirect_uri,
        )
        if not tokens.email_address:
            raise BadRequestError("Email provider did not return an authorized mailbox address.")

        normalized_email = tokens.email_address.strip().lower()
        existing = await self._repo.get_active_account_by_email(
            session,
            organization_id=state_record.organization_id,
            provider=provider_enum.value,
            email_address=normalized_email,
        )
        enc_access = self._cipher.encrypt(tokens.access_token)
        enc_refresh = (
            self._cipher.encrypt(tokens.refresh_token) if tokens.refresh_token else None
        )

        if existing is not None:
            existing.status = EmailAccountStatus.ACTIVE.value
            existing.display_name = tokens.display_name or existing.display_name
            existing.scopes = tokens.scopes
            existing.encrypted_access_token = enc_access
            if enc_refresh is not None:
                existing.encrypted_refresh_token = enc_refresh
            existing.token_expires_at = tokens.expires_at
            existing.oauth_subject_id = tokens.subject_id or existing.oauth_subject_id
            existing.sync_interval_minutes = state_record.sync_interval_minutes
            existing.filter_rules = state_record.filter_rules
            existing.last_error = None
            await session.flush()
            await session.refresh(existing)
            account = existing
            event_type = "email_account.reconnected"
        else:
            account = EmailAccount(
                organization_id=state_record.organization_id,
                connected_by_user_id=actor.user_id if actor else state_record.user_id,
                provider=provider_enum.value,
                email_address=normalized_email,
                display_name=tokens.display_name,
                status=EmailAccountStatus.ACTIVE.value,
                scopes=tokens.scopes,
                encrypted_access_token=enc_access,
                encrypted_refresh_token=enc_refresh,
                token_expires_at=tokens.expires_at,
                oauth_subject_id=tokens.subject_id,
                sync_interval_minutes=state_record.sync_interval_minutes,
                auto_sync_enabled=True,
                filter_rules=state_record.filter_rules,
            )
            await self._repo.create_account(session, account)
            event_type = "email_account.connected"

        await self._audit.record_event(
            session,
            event_type=event_type,
            resource_type="email_account",
            resource_id=account.id,
            actor_user_id=actor.user_id if actor else state_record.user_id,
            organization_id=state_record.organization_id,
            metadata={"provider": provider_enum.value, "email_address": normalized_email},
        )
        return EmailOAuthCallbackResponse(
            account=_to_account_read(account),
            message="Recruitment email account connected and encrypted credentials stored.",
        )

    async def list_accounts(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        limit: int,
        offset: int,
        include_disconnected: bool = False,
    ) -> EmailAccountListResponse:
        items, total = await self._repo.list_accounts(
            session,
            organization_id=organization_id,
            limit=limit,
            offset=offset,
            include_disconnected=include_disconnected,
        )
        reads = [_to_account_read(item) for item in items]
        return EmailAccountListResponse(
            items=reads,
            meta=PageMeta(
                total=total,
                limit=limit,
                offset=offset,
                has_more=(offset + len(reads)) < total,
            ),
        )

    async def get_account(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        account_id: UUID,
    ) -> EmailAccountRead:
        account = await self._repo.get_account_by_id(
            session, organization_id=organization_id, account_id=account_id
        )
        if account is None:
            raise ResourceNotFoundError("Email account not found.")
        return _to_account_read(account)

    async def update_account(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        account_id: UUID,
        payload: EmailAccountUpdate,
    ) -> EmailAccountRead:
        account = await self._repo.get_account_by_id_for_update(
            session, organization_id=organization_id, account_id=account_id
        )
        if account is None:
            raise ResourceNotFoundError("Email account not found.")

        updates = payload.model_dump(exclude_unset=True)
        if "display_name" in updates:
            account.display_name = updates["display_name"]
        if "sync_interval_minutes" in updates and updates["sync_interval_minutes"] is not None:
            account.sync_interval_minutes = updates["sync_interval_minutes"]
        if "auto_sync_enabled" in updates and updates["auto_sync_enabled"] is not None:
            account.auto_sync_enabled = updates["auto_sync_enabled"]
        if "filter_rules" in updates and updates["filter_rules"] is not None:
            account.filter_rules = (
                payload.filter_rules.model_dump(mode="json") if payload.filter_rules else {}
            )

        await session.flush()
        await session.refresh(account)
        await self._audit.record_event(
            session,
            event_type="email_account.updated",
            resource_type="email_account",
            resource_id=account.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"changed_fields": list(updates.keys())},
        )
        return _to_account_read(account)

    async def disconnect_account(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        account_id: UUID,
    ) -> EmailAccountRead:
        account = await self._repo.get_account_by_id_for_update(
            session, organization_id=organization_id, account_id=account_id
        )
        if account is None:
            raise ResourceNotFoundError("Email account not found.")

        provider = self._providers.get_provider(account.provider)
        import contextlib

        if account.encrypted_refresh_token:
            with contextlib.suppress(Exception):
                refresh_tok = self._cipher.decrypt(account.encrypted_refresh_token)
                await provider.revoke_token(token=refresh_tok)
        elif account.encrypted_access_token:
            with contextlib.suppress(Exception):
                access_tok = self._cipher.decrypt(account.encrypted_access_token)
                await provider.revoke_token(token=access_tok)

        account.status = EmailAccountStatus.DISCONNECTED.value
        account.auto_sync_enabled = False
        account.encrypted_access_token = None
        account.encrypted_refresh_token = None
        account.token_expires_at = None
        account.disconnected_at = datetime.now(tz=UTC)
        await session.flush()
        await session.refresh(account)

        await self._audit.record_event(
            session,
            event_type="email_account.disconnected",
            resource_type="email_account",
            resource_id=account.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"provider": account.provider},
        )
        return _to_account_read(account)

    async def _ensure_access_token(
        self, session: AsyncSession, *, account: EmailAccount
    ) -> str:
        if not account.encrypted_access_token:
            raise TokenRefreshError("Email account has no active access token.")

        needs_refresh = False
        if account.token_expires_at is not None:
            needs_refresh = account.token_expires_at <= datetime.now(tz=UTC) + timedelta(
                seconds=90
            )

        if not needs_refresh:
            return self._cipher.decrypt(account.encrypted_access_token)

        if not account.encrypted_refresh_token:
            account.status = EmailAccountStatus.TOKEN_EXPIRED.value
            account.last_error = "Access token expired and no refresh token is available."
            await session.flush()
            raise TokenRefreshError(account.last_error)

        provider = self._providers.get_provider(account.provider)
        refresh_tok = self._cipher.decrypt(account.encrypted_refresh_token)
        try:
            refreshed = await provider.refresh_access_token(refresh_token=refresh_tok)
        except TokenRefreshError as exc:
            account.status = EmailAccountStatus.TOKEN_EXPIRED.value
            account.last_error = exc.message
            await session.flush()
            raise

        account.encrypted_access_token = self._cipher.encrypt(refreshed.access_token)
        if refreshed.refresh_token:
            account.encrypted_refresh_token = self._cipher.encrypt(refreshed.refresh_token)
        account.token_expires_at = refreshed.expires_at
        if refreshed.scopes:
            account.scopes = refreshed.scopes
        account.status = EmailAccountStatus.ACTIVE.value
        account.last_error = None
        await session.flush()
        return refreshed.access_token

    async def sync_account(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        account_id: UUID,
        trigger: EmailSyncTrigger = EmailSyncTrigger.MANUAL,
        actor_user_id: UUID | None = None,
    ) -> EmailSyncTriggerResponse:
        account = await self._repo.get_account_by_id_for_update(
            session, organization_id=organization_id, account_id=account_id
        )
        if account is None:
            raise ResourceNotFoundError("Email account not found.")
        if account.status == EmailAccountStatus.DISCONNECTED.value:
            raise ConflictError("Disconnected email accounts cannot be synced.")

        now = datetime.now(tz=UTC)
        history = EmailSyncHistory(
            organization_id=organization_id,
            email_account_id=account.id,
            trigger_type=trigger.value,
            status=EmailSyncStatus.RUNNING.value,
            started_at=now,
            cursor_before=account.sync_cursor,
            correlation_id=correlation_id_ctx.get(),
        )
        await self._repo.create_sync_history(session, history)

        created_doc_ids: list[UUID] = []
        messages_fetched = 0
        messages_processed = 0
        attachments_extracted = 0
        duplicates_skipped = 0
        rules = EmailFilterRules.model_validate(account.filter_rules or {})
        provider = self._providers.get_provider(account.provider)

        try:
            access_token = await self._ensure_access_token(session, account=account)
            try:
                batch = await provider.fetch_messages(
                    access_token=access_token,
                    cursor=account.sync_cursor,
                    max_results=self._settings.EMAIL_SYNC_MAX_MESSAGES_PER_RUN,
                )
            except TokenRefreshError:
                # Force token expiry refresh once on unexpected 401
                account.token_expires_at = datetime.now(tz=UTC) - timedelta(seconds=10)
                access_token = await self._ensure_access_token(session, account=account)
                batch = await provider.fetch_messages(
                    access_token=access_token,
                    cursor=account.sync_cursor,
                    max_results=self._settings.EMAIL_SYNC_MAX_MESSAGES_PER_RUN,
                )

            messages_fetched = len(batch.messages)
            for msg in batch.messages:
                existing_msg = await self._repo.get_ingested_email_by_provider_msg(
                    session,
                    organization_id=organization_id,
                    email_account_id=account.id,
                    provider_message_id=msg.provider_message_id,
                )
                if existing_msg is not None:
                    duplicates_skipped += 1
                    continue

                should_ingest, filter_reason = evaluate_email_filters(
                    msg,
                    rules,
                    default_max_size_bytes=self._settings.RESUME_MAX_FILE_SIZE_BYTES,
                )

                email_row = IngestedEmail(
                    organization_id=organization_id,
                    email_account_id=account.id,
                    sync_history_id=history.id,
                    provider=account.provider,
                    provider_message_id=msg.provider_message_id,
                    provider_thread_id=msg.provider_thread_id,
                    internet_message_id=msg.internet_message_id,
                    sender_email=msg.sender_email.strip().lower(),
                    sender_name=msg.sender_name,
                    recipient_emails=msg.recipient_emails,
                    subject=msg.subject,
                    body_preview=msg.body_preview,
                    received_at=msg.received_at,
                    status=(
                        IngestedEmailStatus.RECEIVED.value
                        if should_ingest
                        else IngestedEmailStatus.FILTERED_OUT.value
                    ),
                    filter_reason=filter_reason,
                    raw_headers_subset=msg.raw_headers_subset,
                    attachments_count=len(msg.attachments),
                )
                await self._repo.create_ingested_email(session, email_row)

                if not should_ingest:
                    for att_meta in msg.attachments:
                        att_row = self._build_attachment_row(
                            organization_id=organization_id,
                            ingested_email_id=email_row.id,
                            provider_attachment_id=att_meta.provider_attachment_id,
                            filename=att_meta.filename,
                            content_type=att_meta.content_type,
                            size_bytes=att_meta.size_bytes,
                            is_inline=att_meta.is_inline,
                            is_resume_candidate=False,
                            status=AttachmentProcessingStatus.SKIPPED_NON_RESUME,
                            skip_reason=filter_reason,
                        )
                        await self._repo.create_attachment(session, att_row)
                    continue

                for att_meta in msg.attachments:
                    is_candidate, skip_reason = classify_attachment_candidate(
                        att_meta,
                        rules,
                        default_max_size_bytes=self._settings.RESUME_MAX_FILE_SIZE_BYTES,
                    )
                    if not is_candidate:
                        att_row = self._build_attachment_row(
                            organization_id=organization_id,
                            ingested_email_id=email_row.id,
                            provider_attachment_id=att_meta.provider_attachment_id,
                            filename=att_meta.filename,
                            content_type=att_meta.content_type,
                            size_bytes=att_meta.size_bytes,
                            is_inline=att_meta.is_inline,
                            is_resume_candidate=False,
                            status=AttachmentProcessingStatus.SKIPPED_NON_RESUME,
                            skip_reason=skip_reason,
                        )
                        await self._repo.create_attachment(session, att_row)
                        continue

                    downloaded = await provider.download_attachment(
                        access_token=access_token,
                        message_id=msg.provider_message_id,
                        attachment_id=att_meta.provider_attachment_id,
                    )
                    checksum = hashlib.sha256(downloaded.content_bytes).hexdigest()
                    att_row = self._build_attachment_row(
                        organization_id=organization_id,
                        ingested_email_id=email_row.id,
                        provider_attachment_id=att_meta.provider_attachment_id,
                        filename=att_meta.filename,
                        content_type=att_meta.content_type,
                        size_bytes=len(downloaded.content_bytes),
                        checksum_sha256=checksum,
                        is_inline=att_meta.is_inline,
                        is_resume_candidate=True,
                        status=AttachmentProcessingStatus.PENDING,
                    )
                    await self._repo.create_attachment(session, att_row)
                    attachments_extracted += 1

                    if self._resume_intake is not None:
                        doc_id, is_dup_file = await self._resume_intake.intake_email_attachment(
                            session,
                            actor_user_id=actor_user_id,
                            organization_id=organization_id,
                            email_account_id=account.id,
                            ingested_email_id=email_row.id,
                            email_attachment_id=att_row.id,
                            target_job_id=rules.default_job_id,
                            filename=att_meta.filename,
                            content_type=att_meta.content_type,
                            content_bytes=downloaded.content_bytes,
                            sender_name=msg.sender_name,
                            sender_email=msg.sender_email,
                            email_subject=msg.subject,
                            email_body_preview=msg.body_preview,
                        )
                        att_row.resume_document_id = doc_id
                        att_row.processing_status = (
                            AttachmentProcessingStatus.SKIPPED_DUPLICATE.value
                            if is_dup_file
                            else AttachmentProcessingStatus.RESUME_CREATED.value
                        )
                        if not is_dup_file:
                            created_doc_ids.append(doc_id)

                email_row.status = IngestedEmailStatus.PROCESSED.value
                email_row.processed_at = datetime.now(tz=UTC)
                messages_processed += 1

            finished_at = datetime.now(tz=UTC)
            account.sync_cursor = batch.next_cursor or account.sync_cursor
            account.last_synced_at = finished_at
            account.last_sync_status = EmailSyncStatus.COMPLETED.value
            account.last_error = None

            history.status = EmailSyncStatus.COMPLETED.value
            history.completed_at = finished_at
            history.messages_fetched = messages_fetched
            history.messages_processed = messages_processed
            history.attachments_extracted = attachments_extracted
            history.duplicates_skipped = duplicates_skipped
            history.cursor_after = account.sync_cursor
            await session.flush()
            await session.refresh(history)
        except Exception as exc:
            finished_at = datetime.now(tz=UTC)
            err_msg = str(exc)[:500]
            history.status = EmailSyncStatus.FAILED.value
            history.completed_at = finished_at
            history.messages_fetched = messages_fetched
            history.messages_processed = messages_processed
            history.attachments_extracted = attachments_extracted
            history.duplicates_skipped = duplicates_skipped
            history.error_message = err_msg
            account.last_sync_status = EmailSyncStatus.FAILED.value
            account.last_error = err_msg
            if isinstance(exc, TokenRefreshError):
                account.status = EmailAccountStatus.TOKEN_EXPIRED.value
            elif isinstance(exc, EmailIntegrationError):
                account.status = EmailAccountStatus.ERROR.value
            await session.flush()
            await session.refresh(history)
            if isinstance(exc, EmailIntegrationError):
                raise
            logger.exception("email_ingestion.sync.failed", extra={"account_id": str(account_id)})
            raise EmailIntegrationError("Email synchronization failed.") from exc

        await self._audit.record_event(
            session,
            event_type="email_account.synced",
            resource_type="email_account",
            resource_id=account.id,
            actor_user_id=actor_user_id,
            organization_id=organization_id,
            metadata={
                "trigger": trigger.value,
                "messages_fetched": messages_fetched,
                "messages_processed": messages_processed,
                "attachments_extracted": attachments_extracted,
                "duplicates_skipped": duplicates_skipped,
            },
        )
        return EmailSyncTriggerResponse(
            sync_history=EmailSyncHistoryRead.model_validate(history),
            created_resume_document_ids=created_doc_ids,
        )

    @staticmethod
    def _build_attachment_row(
        *,
        organization_id: UUID,
        ingested_email_id: UUID,
        provider_attachment_id: str,
        filename: str,
        content_type: str,
        size_bytes: int,
        is_inline: bool,
        is_resume_candidate: bool,
        status: AttachmentProcessingStatus,
        checksum_sha256: str | None = None,
        skip_reason: str | None = None,
    ) -> Any:
        from app.modules.email_ingestion.models import EmailAttachment

        return EmailAttachment(
            organization_id=organization_id,
            ingested_email_id=ingested_email_id,
            provider_attachment_id=provider_attachment_id,
            filename=filename[:255],
            content_type=content_type[:255],
            size_bytes=size_bytes,
            checksum_sha256=checksum_sha256,
            is_inline=is_inline,
            is_resume_candidate=is_resume_candidate,
            processing_status=status.value,
            skip_reason=skip_reason,
        )

    async def handle_gmail_webhook(
        self,
        session: AsyncSession,
        *,
        verification_token: str | None,
        email_address: str,
        history_id: str | None = None,
    ) -> EmailWebhookAckResponse:
        expected = (
            self._settings.GMAIL_WEBHOOK_VERIFICATION_TOKEN.get_secret_value()
            if self._settings.GMAIL_WEBHOOK_VERIFICATION_TOKEN
            else None
        )
        if not expected or not verification_token or not hmac.compare_digest(
            verification_token, expected
        ):
            raise AuthorizationError("Invalid Gmail webhook verification token.")

        accounts = await self._repo.find_active_accounts_by_email_address(
            session, provider=EmailAccountProvider.GMAIL.value, email_address=email_address
        )
        synced = 0
        for acc in accounts:
            await self.sync_account(
                session,
                organization_id=acc.organization_id,
                account_id=acc.id,
                trigger=EmailSyncTrigger.WEBHOOK,
            )
            synced += 1
        return EmailWebhookAckResponse(
            accepted=True,
            processed_accounts=synced,
            detail=f"Gmail notification processed (history_id={history_id or 'none'}).",
        )

    async def handle_microsoft_webhook(
        self,
        session: AsyncSession,
        *,
        notifications: list[dict[str, Any]],
    ) -> EmailWebhookAckResponse:
        expected_state = (
            self._settings.MICROSOFT_WEBHOOK_CLIENT_STATE.get_secret_value()
            if self._settings.MICROSOFT_WEBHOOK_CLIENT_STATE
            else None
        )
        if not expected_state:
            raise AuthorizationError("Microsoft webhook clientState is not configured.")

        synced_account_ids: set[UUID] = set()
        for item in notifications:
            client_state = str(item.get("clientState") or "")
            if not hmac.compare_digest(client_state, expected_state):
                raise AuthorizationError("Invalid Microsoft Graph webhook clientState.")
            subscription_id = str(item.get("subscriptionId") or "").strip()
            if not subscription_id:
                continue
            acc = await self._repo.find_account_by_subscription_id(
                session,
                provider=EmailAccountProvider.MICROSOFT.value,
                subscription_id=subscription_id,
            )
            if acc is not None and acc.id not in synced_account_ids:
                await self.sync_account(
                    session,
                    organization_id=acc.organization_id,
                    account_id=acc.id,
                    trigger=EmailSyncTrigger.WEBHOOK,
                )
                synced_account_ids.add(acc.id)

        return EmailWebhookAckResponse(
            accepted=True,
            processed_accounts=len(synced_account_ids),
            detail="Microsoft Graph change notifications processed.",
        )

    async def list_sync_history(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        account_id: UUID,
        limit: int,
        offset: int,
    ) -> EmailSyncHistoryListResponse:
        account = await self._repo.get_account_by_id(
            session,
            organization_id=organization_id,
            account_id=account_id,
            include_disconnected=True,
        )
        if account is None:
            raise ResourceNotFoundError("Email account not found.")
        items, total = await self._repo.list_sync_history(
            session,
            organization_id=organization_id,
            account_id=account_id,
            limit=limit,
            offset=offset,
        )
        reads = [EmailSyncHistoryRead.model_validate(item) for item in items]
        return EmailSyncHistoryListResponse(
            items=reads,
            meta=PageMeta(
                total=total,
                limit=limit,
                offset=offset,
                has_more=(offset + len(reads)) < total,
            ),
        )

    async def list_ingested_emails(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        email_account_id: UUID | None = None,
        status: IngestedEmailStatus | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> IngestedEmailListResponse:
        items, total = await self._repo.list_ingested_emails(
            session,
            organization_id=organization_id,
            email_account_id=email_account_id,
            status=status,
            limit=limit,
            offset=offset,
        )
        att_map = await self._repo.list_attachments_for_emails(
            session, organization_id=organization_id, email_ids=[e.id for e in items]
        )
        reads = [
            IngestedEmailRead.model_validate(e).model_copy(
                update={
                    "attachments": [
                        EmailAttachmentRead.model_validate(a) for a in att_map.get(e.id, [])
                    ]
                }
            )
            for e in items
        ]
        return IngestedEmailListResponse(
            items=reads,
            meta=PageMeta(
                total=total,
                limit=limit,
                offset=offset,
                has_more=(offset + len(reads)) < total,
            ),
        )

    async def get_ingested_email(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        email_id: UUID,
    ) -> IngestedEmailRead:
        email_row = await self._repo.get_ingested_email_by_id(
            session, organization_id=organization_id, email_id=email_id
        )
        if email_row is None:
            raise ResourceNotFoundError("Ingested email not found.")
        att_map = await self._repo.list_attachments_for_emails(
            session, organization_id=organization_id, email_ids=[email_row.id]
        )
        return IngestedEmailRead.model_validate(email_row).model_copy(
            update={
                "attachments": [
                    EmailAttachmentRead.model_validate(a) for a in att_map.get(email_row.id, [])
                ]
            }
        )

    async def reprocess_ingested_email(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        email_id: UUID,
    ) -> EmailSyncTriggerResponse:
        email_row = await self._repo.get_ingested_email_by_id(
            session, organization_id=organization_id, email_id=email_id
        )
        if email_row is None:
            raise ResourceNotFoundError("Ingested email not found.")
        account = await self._repo.get_account_by_id(
            session, organization_id=organization_id, account_id=email_row.email_account_id
        )
        if account is None or account.status == EmailAccountStatus.DISCONNECTED.value:
            raise ConflictError("Associated email account is disconnected.")

        att_map = await self._repo.list_attachments_for_emails(
            session, organization_id=organization_id, email_ids=[email_row.id]
        )
        attachments = att_map.get(email_row.id, [])
        provider = self._providers.get_provider(account.provider)
        access_token = await self._ensure_access_token(session, account=account)
        rules = EmailFilterRules.model_validate(account.filter_rules or {})

        history = EmailSyncHistory(
            organization_id=organization_id,
            email_account_id=account.id,
            trigger_type=EmailSyncTrigger.MANUAL.value,
            status=EmailSyncStatus.RUNNING.value,
            started_at=datetime.now(tz=UTC),
            messages_fetched=1,
            correlation_id=correlation_id_ctx.get(),
        )
        await self._repo.create_sync_history(session, history)

        created_doc_ids: list[UUID] = []
        extracted = 0
        for att in attachments:
            if not att.is_resume_candidate:
                continue
            if att.resume_document_id is not None:
                created_doc_ids.append(att.resume_document_id)
                continue
            downloaded = await provider.download_attachment(
                access_token=access_token,
                message_id=email_row.provider_message_id,
                attachment_id=att.provider_attachment_id,
            )
            att.checksum_sha256 = hashlib.sha256(downloaded.content_bytes).hexdigest()
            att.size_bytes = len(downloaded.content_bytes)
            extracted += 1
            if self._resume_intake is not None:
                doc_id, is_dup = await self._resume_intake.intake_email_attachment(
                    session,
                    actor_user_id=actor.user_id,
                    organization_id=organization_id,
                    email_account_id=account.id,
                    ingested_email_id=email_row.id,
                    email_attachment_id=att.id,
                    target_job_id=rules.default_job_id,
                    filename=att.filename,
                    content_type=att.content_type,
                    content_bytes=downloaded.content_bytes,
                    sender_name=email_row.sender_name,
                    sender_email=email_row.sender_email,
                    email_subject=email_row.subject,
                    email_body_preview=email_row.body_preview,
                )
                att.resume_document_id = doc_id
                att.processing_status = (
                    AttachmentProcessingStatus.SKIPPED_DUPLICATE.value
                    if is_dup
                    else AttachmentProcessingStatus.RESUME_CREATED.value
                )
                if not is_dup:
                    created_doc_ids.append(doc_id)

        email_row.status = IngestedEmailStatus.PROCESSED.value
        email_row.processed_at = datetime.now(tz=UTC)
        history.status = EmailSyncStatus.COMPLETED.value
        history.completed_at = datetime.now(tz=UTC)
        history.messages_processed = 1
        history.attachments_extracted = extracted
        await session.flush()
        await session.refresh(history)

        await self._audit.record_event(
            session,
            event_type="ingested_email.reprocessed",
            resource_type="ingested_email",
            resource_id=email_row.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"created_resume_count": len(created_doc_ids)},
        )
        return EmailSyncTriggerResponse(
            sync_history=EmailSyncHistoryRead.model_validate(history),
            created_resume_document_ids=created_doc_ids,
        )
