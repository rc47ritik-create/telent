"""Authorization repository for roles, permissions, and assignments."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.authorization.models import (
    Permission,
    Role,
    RolePermission,
    UserRoleAssignment,
)
from app.modules.organizations.models import (
    MembershipStatus,
    Organization,
    OrganizationMembership,
    OrganizationStatus,
)


class AuthorizationRepository:
    """Queries and persists RBAC entities and active tenant memberships."""

    async def get_system_role_by_name(self, session: AsyncSession, name: str) -> Role | None:
        stmt = select(Role).where(
            Role.name == name.strip().lower(),
            Role.organization_id.is_(None),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_role_for_org(
        self, session: AsyncSession, *, name: str, organization_id: UUID
    ) -> Role | None:
        normalized = name.strip().lower()
        stmt = select(Role).where(
            Role.name == normalized,
            (Role.organization_id.is_(None)) | (Role.organization_id == organization_id),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_roles_for_org(self, session: AsyncSession, organization_id: UUID) -> list[Role]:
        stmt = (
            select(Role)
            .where((Role.organization_id.is_(None)) | (Role.organization_id == organization_id))
            .order_by(Role.scope, Role.name)
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_permissions_for_role_ids(
        self, session: AsyncSession, role_ids: list[UUID]
    ) -> dict[UUID, list[str]]:
        if not role_ids:
            return {}
        stmt = (
            select(RolePermission.role_id, Permission.permission_key)
            .join(Permission, Permission.id == RolePermission.permission_id)
            .where(RolePermission.role_id.in_(role_ids))
        )
        mapping: dict[UUID, list[str]] = {rid: [] for rid in role_ids}
        for role_id, perm_key in (await session.execute(stmt)).all():
            mapping.setdefault(role_id, []).append(perm_key)
        return mapping

    async def get_user_active_memberships_with_orgs(
        self, session: AsyncSession, user_id: UUID
    ) -> list[tuple[OrganizationMembership, Organization]]:
        stmt = (
            select(OrganizationMembership, Organization)
            .join(Organization, Organization.id == OrganizationMembership.organization_id)
            .where(
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.membership_status == MembershipStatus.ACTIVE.value,
                Organization.status == OrganizationStatus.ACTIVE.value,
            )
        )
        return [(row[0], row[1]) for row in (await session.execute(stmt)).all()]

    async def get_user_role_assignments_with_roles(
        self, session: AsyncSession, user_id: UUID
    ) -> list[tuple[UserRoleAssignment, Role]]:
        stmt = (
            select(UserRoleAssignment, Role)
            .join(Role, Role.id == UserRoleAssignment.role_id)
            .where(UserRoleAssignment.user_id == user_id)
        )
        return [(row[0], row[1]) for row in (await session.execute(stmt)).all()]

    async def get_assignment_by_id(
        self, session: AsyncSession, assignment_id: UUID
    ) -> tuple[UserRoleAssignment, Role] | None:
        stmt = (
            select(UserRoleAssignment, Role)
            .join(Role, Role.id == UserRoleAssignment.role_id)
            .where(UserRoleAssignment.id == assignment_id)
        )
        row = (await session.execute(stmt)).first()
        return (row[0], row[1]) if row is not None else None

    async def find_existing_assignment(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        role_id: UUID,
        organization_id: UUID | None,
    ) -> UserRoleAssignment | None:
        if organization_id is None:
            stmt = select(UserRoleAssignment).where(
                UserRoleAssignment.user_id == user_id,
                UserRoleAssignment.role_id == role_id,
                UserRoleAssignment.organization_id.is_(None),
            )
        else:
            stmt = select(UserRoleAssignment).where(
                UserRoleAssignment.user_id == user_id,
                UserRoleAssignment.role_id == role_id,
                UserRoleAssignment.organization_id == organization_id,
            )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def create_assignment(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        role_id: UUID,
        organization_id: UUID | None,
        assigned_by: UUID | None,
    ) -> UserRoleAssignment:
        assignment = UserRoleAssignment(
            user_id=user_id,
            role_id=role_id,
            organization_id=organization_id,
            assigned_by=assigned_by,
        )
        session.add(assignment)
        await session.flush()
        return assignment

    async def delete_assignment(
        self, session: AsyncSession, assignment: UserRoleAssignment
    ) -> None:
        await session.delete(assignment)
        await session.flush()
