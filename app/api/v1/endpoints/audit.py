"""Restricted append-only audit log query endpoint."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth_dependencies import require_authenticated_user
from app.api.v1.dependencies import get_audit_service, get_db_session
from app.core.exceptions import AuthorizationError
from app.modules.audit.schemas import AuditLogListResponse, AuditLogRead
from app.modules.audit.service import AuditService
from app.modules.authorization.service import PrincipalContext

router = APIRouter(prefix="/audit-logs", tags=["Audit"])


@router.get(
    "",
    response_model=AuditLogListResponse,
    status_code=status.HTTP_200_OK,
    summary="Query security audit events within authorized scope",
)
async def list_audit_logs(
    principal: Annotated[PrincipalContext, Depends(require_authenticated_user)],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    audit_service: Annotated[AuditService, Depends(get_audit_service)],
    organization_id: UUID | None = None,
    event_type: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AuditLogListResponse:
    if organization_id is None:
        if not principal.is_platform_admin:
            await audit_service.record_event(
                db_session,
                event_type="authz.audit_read_denied",
                resource_type="audit_log",
                actor_user_id=principal.user_id,
            )
            await db_session.commit()
            raise AuthorizationError(
                "Platform administrator privileges are required for global audit logs."
            )
    else:
        allowed = principal.is_platform_admin or principal.has_org_permission(
            organization_id, "audit.read"
        )
        if not allowed:
            await audit_service.record_event(
                db_session,
                event_type="authz.audit_read_denied",
                resource_type="audit_log",
                actor_user_id=principal.user_id,
                organization_id=organization_id,
            )
            await db_session.commit()
            raise AuthorizationError("Insufficient permissions to read organization audit logs.")

    rows, total = await audit_service.list_events(
        db_session,
        organization_id=organization_id,
        event_type=event_type,
        limit=limit,
        offset=offset,
    )
    return AuditLogListResponse(
        items=[AuditLogRead.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )
