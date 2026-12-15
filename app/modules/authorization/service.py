"""Server-side RBAC policy engine, principal context resolution, and anti-escalation guards."""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConflictError,
    ResourceNotFoundError,
)
from app.modules.audit.service import AuditService
from app.modules.authorization.constants import SystemRole
from app.modules.authorization.models import RoleScope, UserRoleAssignment
from app.modules.authorization.repository import AuthorizationRepository
from app.modules.authorization.schemas import RoleAssignmentRead, RoleRead
from app.modules.identity.models import User, UserStatus
from app.modules.identity.repository import IdentityRepository
from app.modules.organizations.models import MembershipStatus
from app.modules.organizations.repository import OrganizationRepository


@dataclass(frozen=True, slots=True)
class OrganizationGrant:
    """Verified active organization membership and effective roles/permissions."""

    organization_id: UUID
    organization_name: str
    organization_slug: str
    membership_status: str
    roles: tuple[str, ...]
    permissions: frozenset[str]


@dataclass(frozen=True, slots=True)
class PrincipalContext:
    """Trusted server-side identity and authorization context (never derived from client claims)."""

    user: User
    session_id: UUID | None
    platform_roles: tuple[str, ...] = field(default_factory=tuple)
    platform_permissions: frozenset[str] = field(default_factory=frozenset)
    memberships: dict[UUID, OrganizationGrant] = field(default_factory=dict)

    @property
    def user_id(self) -> UUID:
        return self.user.id

    @property
    def is_platform_admin(self) -> bool:
        return SystemRole.PLATFORM_ADMIN.value in self.platform_roles

    @property
    def active_organization_ids(self) -> tuple[UUID, ...]:
        return tuple(self.memberships.keys())

    def has_platform_permission(self, permission_key: str) -> bool:
        return self.is_platform_admin and permission_key in self.platform_permissions

    def has_org_permission(self, organization_id: UUID, permission_key: str) -> bool:
        grant = self.memberships.get(organization_id)
        if grant is None:
            return False
        return permission_key in grant.permissions

    def has_org_role(self, organization_id: UUID, role_name: str) -> bool:
        grant = self.memberships.get(organization_id)
        if grant is None:
            return False
        return role_name in grant.roles


class AuthorizationService:
    """Resolves authoritative RBAC permissions and enforces anti-escalation policies."""

    def __init__(
        self,
        *,
        authz_repo: AuthorizationRepository | None = None,
        identity_repo: IdentityRepository | None = None,
        org_repo: OrganizationRepository | None = None,
        audit_service: AuditService | None = None,
    ) -> None:
        self._authz_repo = authz_repo or AuthorizationRepository()
        self._identity_repo = identity_repo or IdentityRepository()
        self._org_repo = org_repo or OrganizationRepository()
        self._audit = audit_service or AuditService()

    async def resolve_principal(
        self,
        session: AsyncSession,
        *,
        user: User,
        session_id: UUID | None,
    ) -> PrincipalContext:
        """Load active memberships, roles, and permissions strictly from PostgreSQL."""
        active_memberships = await self._authz_repo.get_user_active_memberships_with_orgs(
            session, user.id
        )
        assignments = await self._authz_repo.get_user_role_assignments_with_roles(session, user.id)

        role_ids = list({role.id for _, role in assignments})
        perm_by_role = await self._authz_repo.get_permissions_for_role_ids(session, role_ids)

        platform_roles: list[str] = []
        platform_perms: set[str] = set()
        org_roles_map: dict[UUID, list[str]] = {}
        org_perms_map: dict[UUID, set[str]] = {}

        active_org_ids = {org.id for _, org in active_memberships}

        for assignment, role in assignments:
            role_perms = set(perm_by_role.get(role.id, []))
            if role.scope == RoleScope.PLATFORM.value and assignment.organization_id is None:
                platform_roles.append(role.name)
                platform_perms.update(role_perms)
            elif (
                role.scope == RoleScope.ORGANIZATION.value
                and assignment.organization_id is not None
                and assignment.organization_id in active_org_ids
            ):
                oid = assignment.organization_id
                org_roles_map.setdefault(oid, []).append(role.name)
                org_perms_map.setdefault(oid, set()).update(role_perms)

        grants: dict[UUID, OrganizationGrant] = {}
        for membership, org in active_memberships:
            grants[org.id] = OrganizationGrant(
                organization_id=org.id,
                organization_name=org.name,
                organization_slug=org.slug,
                membership_status=membership.membership_status,
                roles=tuple(sorted(set(org_roles_map.get(org.id, [])))),
                permissions=frozenset(org_perms_map.get(org.id, set())),
            )

        return PrincipalContext(
            user=user,
            session_id=session_id,
            platform_roles=tuple(sorted(set(platform_roles))),
            platform_permissions=frozenset(platform_perms),
            memberships=grants,
        )

    async def list_roles_for_organization(
        self, session: AsyncSession, organization_id: UUID
    ) -> list[RoleRead]:
        """List roles visible within an organization with their seeded permissions."""
        roles = await self._authz_repo.list_roles_for_org(session, organization_id)
        perm_map = await self._authz_repo.get_permissions_for_role_ids(
            session, [r.id for r in roles]
        )
        return [
            RoleRead(
                id=role.id,
                name=role.name,
                scope=role.scope,
                description=role.description,
                is_system_role=role.is_system_role,
                organization_id=role.organization_id,
                permissions=sorted(perm_map.get(role.id, [])),
            )
            for role in roles
        ]

    async def assign_role(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        target_user_id: UUID,
        role_name: str,
        organization_id: UUID | None,
    ) -> RoleAssignmentRead:
        """Assign a role while enforcing scope, membership, and anti-escalation rules."""
        normalized_role = role_name.strip().lower()

        if target_user_id == actor.user_id:
            await self._audit.record_event(
                session,
                event_type="authz.self_role_assignment_denied",
                resource_type="user_role_assignment",
                resource_id=target_user_id,
                actor_user_id=actor.user_id,
                organization_id=organization_id,
                metadata={"role_name": normalized_role},
            )
            await session.commit()
            raise AuthorizationError("Users cannot modify their own role assignments.")

        role = (
            await self._authz_repo.get_role_for_org(
                session, name=normalized_role, organization_id=organization_id
            )
            if organization_id is not None
            else await self._authz_repo.get_system_role_by_name(session, normalized_role)
        )
        if role is None:
            raise ResourceNotFoundError("Role does not exist.")

        # Validate role scope & authority
        if role.scope == RoleScope.PLATFORM.value:
            if not actor.is_platform_admin:
                await self._audit.record_event(
                    session,
                    event_type="authz.privilege_escalation_denied",
                    resource_type="user_role_assignment",
                    resource_id=target_user_id,
                    actor_user_id=actor.user_id,
                    organization_id=organization_id,
                    metadata={"attempted_role": role.name},
                )
                await session.commit()
                raise AuthorizationError("Only platform administrators can assign platform roles.")
            if organization_id is not None:
                raise BadRequestError(
                    "Platform-scoped roles cannot be assigned to an organization."
                )
        else:
            if organization_id is None:
                raise BadRequestError("Organization-scoped roles require an organization_id.")
            if not (
                actor.is_platform_admin or actor.has_org_permission(organization_id, "roles.assign")
            ):
                await self._audit.record_event(
                    session,
                    event_type="authz.role_assignment_denied",
                    resource_type="user_role_assignment",
                    resource_id=target_user_id,
                    actor_user_id=actor.user_id,
                    organization_id=organization_id,
                    metadata={"attempted_role": role.name},
                )
                await session.commit()
                raise AuthorizationError(
                    "You are not authorized to assign roles in this organization."
                )

            membership = await self._org_repo.get_membership(
                session, user_id=target_user_id, organization_id=organization_id
            )
            if membership is None or membership.membership_status != MembershipStatus.ACTIVE.value:
                raise BadRequestError(
                    "Target user must hold an active membership in the organization."
                )

        target_user = await self._identity_repo.get_by_id(session, target_user_id)
        if target_user is None:
            raise ResourceNotFoundError("Target user not found.")

        existing = await self._authz_repo.find_existing_assignment(
            session,
            user_id=target_user_id,
            role_id=role.id,
            organization_id=organization_id,
        )
        if existing is not None:
            raise ConflictError("User already holds this role in the specified scope.")

        assignment = await self._authz_repo.create_assignment(
            session,
            user_id=target_user_id,
            role_id=role.id,
            organization_id=organization_id,
            assigned_by=actor.user_id,
        )
        await self._audit.record_event(
            session,
            event_type="authz.role_assigned",
            resource_type="user_role_assignment",
            resource_id=assignment.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"target_user_id": str(target_user_id), "role_name": role.name},
        )
        return RoleAssignmentRead(
            id=assignment.id,
            user_id=assignment.user_id,
            role_id=assignment.role_id,
            role_name=role.name,
            scope=role.scope,
            organization_id=assignment.organization_id,
            assigned_by=assignment.assigned_by,
            created_at=assignment.created_at,
        )

    async def revoke_role_assignment(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        assignment_id: UUID,
        organization_id: UUID | None,
    ) -> UserRoleAssignment:
        """Revoke a role assignment with cross-tenant IDOR protection and self-guard."""
        found = await self._authz_repo.get_assignment_by_id(session, assignment_id)
        if found is None:
            raise ResourceNotFoundError("Role assignment not found.")
        assignment, role = found

        if organization_id is not None and assignment.organization_id != organization_id:
            # Prevent cross-organization IDOR revocation
            raise ResourceNotFoundError("Role assignment not found in this organization.")

        if assignment.user_id == actor.user_id:
            await self._audit.record_event(
                session,
                event_type="authz.self_role_revocation_denied",
                resource_type="user_role_assignment",
                resource_id=assignment.id,
                actor_user_id=actor.user_id,
                organization_id=assignment.organization_id,
            )
            await session.commit()
            raise AuthorizationError("Users cannot revoke their own role assignments.")

        if role.scope == RoleScope.PLATFORM.value and not actor.is_platform_admin:
            raise AuthorizationError("Only platform administrators can revoke platform roles.")

        if assignment.organization_id is not None and not (
            actor.is_platform_admin
            or actor.has_org_permission(assignment.organization_id, "roles.assign")
        ):
            raise AuthorizationError("Not authorized to revoke roles in this organization.")

        await self._authz_repo.delete_assignment(session, assignment)
        target_user = await self._identity_repo.get_by_id(session, assignment.user_id)
        if target_user is not None:
            target_user.token_version += 1
            await session.flush()

        await self._audit.record_event(
            session,
            event_type="authz.role_revoked",
            resource_type="user_role_assignment",
            resource_id=assignment.id,
            actor_user_id=actor.user_id,
            organization_id=assignment.organization_id,
            metadata={"target_user_id": str(assignment.user_id), "role_name": role.name},
        )
        return assignment

    async def get_active_principal_by_user_id(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        label: str = "user",
    ) -> PrincipalContext:
        """Load an active user's authoritative PrincipalContext by user_id."""
        user = await self._identity_repo.get_by_id(session, user_id)
        if user is None:
            raise ResourceNotFoundError(f"Target {label} user not found.")
        if user.status != UserStatus.ACTIVE.value:
            raise BadRequestError(f"Target {label} user account is not active.")
        return await self.resolve_principal(session, user=user, session_id=None)

    @staticmethod
    def build_system_actor(
        *,
        organization_id: UUID,
        actor_user_id: UUID | None = None,
    ) -> PrincipalContext:
        """Construct a system-scoped PrincipalContext for automated background workers."""
        from types import SimpleNamespace
        from typing import cast

        synthetic_user = cast(User, SimpleNamespace(id=actor_user_id))
        grant = OrganizationGrant(
            organization_id=organization_id,
            organization_name="system-worker",
            organization_slug="system-worker",
            membership_status=MembershipStatus.ACTIVE.value,
            roles=("system_worker",),
            permissions=frozenset(),
        )
        return PrincipalContext(
            user=synthetic_user,
            session_id=None,
            platform_roles=(),
            platform_permissions=frozenset(),
            memberships={organization_id: grant},
        )

