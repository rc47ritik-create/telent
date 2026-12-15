"""Tenant-isolated organization, membership, and RBAC management endpoints."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth_dependencies import (
    require_authenticated_user,
    require_permission,
    require_platform_admin,
)
from app.api.v1.dependencies import (
    get_audit_service,
    get_authz_service,
    get_db_session,
    get_org_service,
)
from app.core.exceptions import AuthorizationError
from app.modules.audit.service import AuditService
from app.modules.authentication.schemas import MessageResponse
from app.modules.authorization.schemas import RoleAssignmentCreate, RoleAssignmentRead, RoleRead
from app.modules.authorization.service import AuthorizationService, PrincipalContext
from app.modules.organizations.models import MembershipStatus
from app.modules.organizations.schemas import (
    MemberInviteRequest,
    MembershipStatusUpdate,
    OrganizationCreate,
    OrganizationMemberRead,
    OrganizationRead,
    OrganizationUpdate,
)
from app.modules.organizations.service import OrganizationService

router = APIRouter(prefix="/organizations", tags=["Organizations & RBAC"])


@router.post(
    "",
    response_model=OrganizationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create organization (platform_admin only)",
)
async def create_organization(
    payload: OrganizationCreate,
    principal: Annotated[PrincipalContext, Depends(require_platform_admin)],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    org_service: Annotated[OrganizationService, Depends(get_org_service)],
) -> OrganizationRead:
    org = await org_service.create_organization(db_session, actor=principal, payload=payload)
    await db_session.commit()
    return OrganizationRead.model_validate(org)


@router.get(
    "/{org_id}",
    response_model=OrganizationRead,
    status_code=status.HTTP_200_OK,
    summary="Read organization details",
)
async def get_organization(
    org_id: UUID,
    _: Annotated[PrincipalContext, Depends(require_permission("organization.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    org_service: Annotated[OrganizationService, Depends(get_org_service)],
) -> OrganizationRead:
    org = await org_service.get_organization(db_session, organization_id=org_id)
    return OrganizationRead.model_validate(org)


@router.patch(
    "/{org_id}",
    response_model=OrganizationRead,
    status_code=status.HTTP_200_OK,
    summary="Update organization settings",
)
async def update_organization(
    org_id: UUID,
    payload: OrganizationUpdate,
    principal: Annotated[PrincipalContext, Depends(require_permission("organization.update"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    org_service: Annotated[OrganizationService, Depends(get_org_service)],
) -> OrganizationRead:
    org = await org_service.update_organization(
        db_session, actor=principal, organization_id=org_id, payload=payload
    )
    await db_session.commit()
    return OrganizationRead.model_validate(org)


@router.get(
    "/{org_id}/members",
    response_model=list[OrganizationMemberRead],
    status_code=status.HTTP_200_OK,
    summary="List organization members",
)
async def list_members(
    org_id: UUID,
    _: Annotated[PrincipalContext, Depends(require_permission("users.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    org_service: Annotated[OrganizationService, Depends(get_org_service)],
) -> list[OrganizationMemberRead]:
    return await org_service.list_members(db_session, organization_id=org_id)


@router.post(
    "/{org_id}/members",
    response_model=OrganizationMemberRead,
    status_code=status.HTTP_201_CREATED,
    summary="Provision or add an organization member with an organization-scoped role",
)
async def add_member(
    org_id: UUID,
    payload: MemberInviteRequest,
    principal: Annotated[PrincipalContext, Depends(require_permission("users.invite"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    org_service: Annotated[OrganizationService, Depends(get_org_service)],
) -> OrganizationMemberRead:
    member = await org_service.add_or_provision_member(
        db_session,
        actor=principal,
        organization_id=org_id,
        payload=payload,
    )
    await db_session.commit()
    return member


@router.patch(
    "/{org_id}/members/{user_id}",
    response_model=OrganizationMemberRead,
    status_code=status.HTTP_200_OK,
    summary="Update organization member status",
)
async def update_member_status(
    org_id: UUID,
    user_id: UUID,
    payload: MembershipStatusUpdate,
    principal: Annotated[PrincipalContext, Depends(require_authenticated_user)],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    org_service: Annotated[OrganizationService, Depends(get_org_service)],
    audit_service: Annotated[AuditService, Depends(get_audit_service)],
) -> OrganizationMemberRead:
    required_perm = (
        "users.disable"
        if payload.membership_status in {MembershipStatus.SUSPENDED, MembershipStatus.REVOKED}
        else "users.update"
    )
    if not (principal.is_platform_admin or principal.has_org_permission(org_id, required_perm)):
        await audit_service.record_event(
            db_session,
            event_type="authz.permission_denied",
            resource_type="organization_membership",
            resource_id=user_id,
            actor_user_id=principal.user_id,
            organization_id=org_id,
            metadata={"required_permission": required_perm},
        )
        await db_session.commit()
        raise AuthorizationError("Insufficient permissions for this organization.")

    updated = await org_service.update_membership_status(
        db_session,
        actor=principal,
        organization_id=org_id,
        target_user_id=user_id,
        new_status=payload.membership_status,
    )
    await db_session.commit()
    return updated


@router.get(
    "/{org_id}/roles",
    response_model=list[RoleRead],
    status_code=status.HTTP_200_OK,
    summary="List roles and permissions visible in organization",
)
async def list_org_roles(
    org_id: UUID,
    _: Annotated[PrincipalContext, Depends(require_permission("roles.read"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    authz_service: Annotated[AuthorizationService, Depends(get_authz_service)],
) -> list[RoleRead]:
    return await authz_service.list_roles_for_organization(db_session, organization_id=org_id)


@router.post(
    "/{org_id}/role-assignments",
    response_model=RoleAssignmentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Assign an organization-scoped role to an active member",
)
async def assign_org_role(
    org_id: UUID,
    payload: RoleAssignmentCreate,
    principal: Annotated[PrincipalContext, Depends(require_permission("roles.assign"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    authz_service: Annotated[AuthorizationService, Depends(get_authz_service)],
) -> RoleAssignmentRead:
    assignment = await authz_service.assign_role(
        db_session,
        actor=principal,
        target_user_id=payload.user_id,
        role_name=payload.role_name,
        organization_id=org_id,
    )
    await db_session.commit()
    return assignment


@router.delete(
    "/{org_id}/role-assignments/{assignment_id}",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Revoke an organization role assignment",
)
async def revoke_org_role(
    org_id: UUID,
    assignment_id: UUID,
    principal: Annotated[PrincipalContext, Depends(require_permission("roles.assign"))],
    db_session: Annotated[AsyncSession, Depends(get_db_session)],
    authz_service: Annotated[AuthorizationService, Depends(get_authz_service)],
) -> MessageResponse:
    await authz_service.revoke_role_assignment(
        db_session,
        actor=principal,
        assignment_id=assignment_id,
        organization_id=org_id,
    )
    await db_session.commit()
    return MessageResponse(message="Role assignment revoked.")
