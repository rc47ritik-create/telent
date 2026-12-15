"""Audit service ensuring redacted, trace-linked, append-only security events."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import redact_mapping, request_id_ctx
from app.modules.audit.models import AuditLog
from app.modules.audit.repository import AuditRepository


class AuditService:
    """Records and queries sanitized security and authorization audit events."""

    def __init__(self, repo: AuditRepository | None = None) -> None:
        self._repo = repo or AuditRepository()

    async def record_event(
        self,
        session: AsyncSession,
        *,
        event_type: str,
        resource_type: str,
        resource_id: str | UUID | None = None,
        actor_user_id: UUID | None = None,
        organization_id: UUID | None = None,
        metadata: dict[str, Any] | None = None,
        request_id: str | None = None,
    ) -> AuditLog:
        """Persist a redacted audit event linked to the active request ID."""
        resolved_req_id = request_id or request_id_ctx.get()
        sanitized_meta = redact_mapping(metadata or {})
        if not isinstance(sanitized_meta, dict):
            sanitized_meta = {}
        return await self._repo.append(
            session,
            actor_user_id=actor_user_id,
            organization_id=organization_id,
            event_type=event_type,
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id is not None else None,
            request_id=resolved_req_id,
            metadata_json=sanitized_meta,
        )

    async def list_events(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID | None = None,
        event_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AuditLog], int]:
        """List audit logs within the authorized organization or platform scope."""
        return await self._repo.list_logs(
            session,
            organization_id=organization_id,
            event_type=event_type,
            limit=limit,
            offset=offset,
        )
