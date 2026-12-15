"""Append-only AuditLog repository (no update or delete operations)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.models import AuditLog


class AuditRepository:
    """Append-only persistence interface for security audit events."""

    async def append(
        self,
        session: AsyncSession,
        *,
        actor_user_id: UUID | None,
        organization_id: UUID | None,
        event_type: str,
        resource_type: str,
        resource_id: str | None,
        request_id: str | None,
        metadata_json: dict[str, Any],
    ) -> AuditLog:
        """Insert a single immutable audit record."""
        record = AuditLog(
            actor_user_id=actor_user_id,
            organization_id=organization_id,
            event_type=event_type,
            resource_type=resource_type,
            resource_id=resource_id,
            request_id=request_id,
            metadata_json=metadata_json,
        )
        session.add(record)
        await session.flush()
        return record

    async def list_logs(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID | None = None,
        event_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AuditLog], int]:
        """Query audit events, optionally filtered by organization_id and event_type."""
        filters = []
        if organization_id is not None:
            filters.append(AuditLog.organization_id == organization_id)
        if event_type is not None:
            filters.append(AuditLog.event_type == event_type)

        count_stmt = select(func.count(AuditLog.id)).where(*filters)
        total = int((await session.execute(count_stmt)).scalar_one())

        stmt = (
            select(AuditLog)
            .where(*filters)
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = list((await session.execute(stmt)).scalars().all())
        return rows, total
