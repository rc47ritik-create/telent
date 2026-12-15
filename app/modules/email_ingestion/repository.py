"""Tenant-scoped repository for email accounts, sync history, ingested emails, and attachments."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.email_ingestion.models import (
    EmailAccount,
    EmailAccountStatus,
    EmailAttachment,
    EmailSyncHistory,
    IngestedEmail,
    IngestedEmailStatus,
)


class EmailIngestionRepository:
    """Persistence layer strictly enforcing organization_id scoping on every query."""

    async def get_account_by_id(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        account_id: UUID,
        include_disconnected: bool = False,
    ) -> EmailAccount | None:
        conditions: list[Any] = [
            EmailAccount.id == account_id,
            EmailAccount.organization_id == organization_id,
        ]
        if not include_disconnected:
            conditions.append(EmailAccount.disconnected_at.is_(None))
        stmt = select(EmailAccount).where(*conditions)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_account_by_id_for_update(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        account_id: UUID,
        include_disconnected: bool = False,
    ) -> EmailAccount | None:
        conditions: list[Any] = [
            EmailAccount.id == account_id,
            EmailAccount.organization_id == organization_id,
        ]
        if not include_disconnected:
            conditions.append(EmailAccount.disconnected_at.is_(None))
        stmt = select(EmailAccount).where(*conditions).with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_active_account_by_email(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        provider: str,
        email_address: str,
    ) -> EmailAccount | None:
        stmt = select(EmailAccount).where(
            EmailAccount.organization_id == organization_id,
            EmailAccount.provider == provider,
            func.lower(EmailAccount.email_address) == email_address.strip().lower(),
            EmailAccount.disconnected_at.is_(None),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def find_active_accounts_by_email_address(
        self, session: AsyncSession, *, provider: str, email_address: str
    ) -> list[EmailAccount]:
        """Lookup active accounts matching a webhook-notified mailbox address."""
        stmt = select(EmailAccount).where(
            EmailAccount.provider == provider,
            func.lower(EmailAccount.email_address) == email_address.strip().lower(),
            EmailAccount.disconnected_at.is_(None),
            EmailAccount.status == EmailAccountStatus.ACTIVE.value,
        )
        return list((await session.execute(stmt)).scalars().all())

    async def find_account_by_subscription_id(
        self, session: AsyncSession, *, provider: str, subscription_id: str
    ) -> EmailAccount | None:
        stmt = select(EmailAccount).where(
            EmailAccount.provider == provider,
            EmailAccount.webhook_subscription_id == subscription_id,
            EmailAccount.disconnected_at.is_(None),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_accounts_due_for_polling(
        self, session: AsyncSession, *, now: datetime, limit: int = 50
    ) -> list[EmailAccount]:
        stmt = (
            select(EmailAccount)
            .where(
                EmailAccount.disconnected_at.is_(None),
                EmailAccount.auto_sync_enabled.is_(True),
                EmailAccount.status == EmailAccountStatus.ACTIVE.value,
            )
            .order_by(EmailAccount.last_synced_at.asc().nulls_first())
            .limit(limit)
        )
        candidates = list((await session.execute(stmt)).scalars().all())
        due: list[EmailAccount] = []
        for acc in candidates:
            if acc.last_synced_at is None:
                due.append(acc)
            else:
                elapsed = (now - acc.last_synced_at).total_seconds()
                if elapsed >= acc.sync_interval_minutes * 60:
                    due.append(acc)
        return due

    async def list_accounts(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        limit: int,
        offset: int,
        include_disconnected: bool = False,
    ) -> tuple[list[EmailAccount], int]:
        conditions: list[Any] = [EmailAccount.organization_id == organization_id]
        if not include_disconnected:
            conditions.append(EmailAccount.disconnected_at.is_(None))
        stmt = (
            select(EmailAccount)
            .where(*conditions)
            .order_by(EmailAccount.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        count_stmt = select(func.count(EmailAccount.id)).where(*conditions)
        items = list((await session.execute(stmt)).scalars().all())
        total = int((await session.execute(count_stmt)).scalar_one())
        return items, total

    async def create_account(self, session: AsyncSession, account: EmailAccount) -> EmailAccount:
        session.add(account)
        await session.flush()
        return account

    async def create_sync_history(
        self, session: AsyncSession, history: EmailSyncHistory
    ) -> EmailSyncHistory:
        session.add(history)
        await session.flush()
        return history

    async def list_sync_history(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        account_id: UUID,
        limit: int,
        offset: int,
    ) -> tuple[list[EmailSyncHistory], int]:
        conditions = [
            EmailSyncHistory.organization_id == organization_id,
            EmailSyncHistory.email_account_id == account_id,
        ]
        stmt = (
            select(EmailSyncHistory)
            .where(*conditions)
            .order_by(EmailSyncHistory.started_at.desc())
            .limit(limit)
            .offset(offset)
        )
        count_stmt = select(func.count(EmailSyncHistory.id)).where(*conditions)
        items = list((await session.execute(stmt)).scalars().all())
        total = int((await session.execute(count_stmt)).scalar_one())
        return items, total

    async def get_ingested_email_by_provider_msg(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        email_account_id: UUID,
        provider_message_id: str,
    ) -> IngestedEmail | None:
        stmt = select(IngestedEmail).where(
            IngestedEmail.organization_id == organization_id,
            IngestedEmail.email_account_id == email_account_id,
            IngestedEmail.provider_message_id == provider_message_id,
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_ingested_email_by_id(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        email_id: UUID,
    ) -> IngestedEmail | None:
        stmt = select(IngestedEmail).where(
            IngestedEmail.organization_id == organization_id,
            IngestedEmail.id == email_id,
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_ingested_emails(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        email_account_id: UUID | None = None,
        status: IngestedEmailStatus | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[IngestedEmail], int]:
        conditions: list[Any] = [IngestedEmail.organization_id == organization_id]
        if email_account_id is not None:
            conditions.append(IngestedEmail.email_account_id == email_account_id)
        if status is not None:
            conditions.append(IngestedEmail.status == status.value)
        stmt = (
            select(IngestedEmail)
            .where(*conditions)
            .order_by(IngestedEmail.received_at.desc(), IngestedEmail.id.asc())
            .limit(limit)
            .offset(offset)
        )
        count_stmt = select(func.count(IngestedEmail.id)).where(*conditions)
        items = list((await session.execute(stmt)).scalars().all())
        total = int((await session.execute(count_stmt)).scalar_one())
        return items, total

    async def create_ingested_email(
        self, session: AsyncSession, email_row: IngestedEmail
    ) -> IngestedEmail:
        session.add(email_row)
        await session.flush()
        return email_row

    async def create_attachment(
        self, session: AsyncSession, attachment: EmailAttachment
    ) -> EmailAttachment:
        session.add(attachment)
        await session.flush()
        return attachment

    async def list_attachments_for_emails(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        email_ids: list[UUID],
    ) -> dict[UUID, list[EmailAttachment]]:
        if not email_ids:
            return {}
        stmt = (
            select(EmailAttachment)
            .where(
                EmailAttachment.organization_id == organization_id,
                EmailAttachment.ingested_email_id.in_(email_ids),
            )
            .order_by(EmailAttachment.created_at.asc())
        )
        grouped: dict[UUID, list[EmailAttachment]] = {eid: [] for eid in email_ids}
        for att in (await session.execute(stmt)).scalars().all():
            grouped.setdefault(att.ingested_email_id, []).append(att)
        return grouped
