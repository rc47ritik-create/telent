"""Organization management and controlled staff provisioning service."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConflictError,
    ResourceNotFoundError,
)
from app.modules.audit.service import AuditService
from app.modules.authentication.passwords import PasswordService
from app.modules.authorization.models import RoleScope
from app.modules.authorization.repository import AuthorizationRepository
from app.modules.authorization.service import PrincipalContext
from app.modules.identity.models import UserStatus
from app.modules.identity.repository import IdentityRepository
from app.modules.organizations.models import MembershipStatus, Organization
from app.modules.organizations.repository import OrganizationRepository
from app.modules.organizations.schemas import (
    MemberInviteRequest,
    OrganizationCreate,
    OrganizationMemberRead,
    OrganizationUpdate,
)


class OrganizationService:
    """Tenant-isolated organization and membership management."""

    def __init__(
        self,
        *,
        org_repo: OrganizationRepository | None = None,
        identity_repo: IdentityRepository | None = None,
        authz_repo: AuthorizationRepository | None = None,
        password_service: PasswordService,
        audit_service: AuditService | None = None,
    ) -> None:
        self._org_repo = org_repo or OrganizationRepository()
        self._identity_repo = identity_repo or IdentityRepository()
        self._authz_repo = authz_repo or AuthorizationRepository()
        self._passwords = password_service
        self._audit = audit_service or AuditService()

    async def create_organization(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        payload: OrganizationCreate,
    ) -> Organization:
        """Create a new tenant organization (platform_admin only)."""
        if not actor.is_platform_admin:
            raise AuthorizationError("Only platform administrators can create organizations.")

        existing = await self._org_repo.get_by_slug(session, payload.slug)
        if existing is not None:
            raise ConflictError("Organization slug already exists.")

        org = await self._org_repo.create(session, name=payload.name, slug=payload.slug)
        await self._audit.record_event(
            session,
            event_type="organization.created",
            resource_type="organization",
            resource_id=org.id,
            actor_user_id=actor.user_id,
            organization_id=org.id,
            metadata={"slug": org.slug},
        )
        return org

    async def get_organization(
        self, session: AsyncSession, *, organization_id: UUID
    ) -> Organization:
        org = await self._org_repo.get_by_id(session, organization_id)
        if org is None:
            raise ResourceNotFoundError("Organization not found.")
        return org

    async def update_organization(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        payload: OrganizationUpdate,
    ) -> Organization:
        org = await self.get_organization(session, organization_id=organization_id)
        if payload.name is not None:
            org.name = payload.name.strip()
        if payload.status is not None:
            org.status = payload.status.value
        await session.flush()

        await self._audit.record_event(
            session,
            event_type="organization.updated",
            resource_type="organization",
            resource_id=org.id,
            actor_user_id=actor.user_id,
            organization_id=org.id,
            metadata={"status": org.status},
        )
        return org

    async def list_members(
        self, session: AsyncSession, *, organization_id: UUID
    ) -> list[OrganizationMemberRead]:
        """List members strictly filtered to the target organization."""
        rows = await self._org_repo.list_members_for_organization(session, organization_id)
        results: list[OrganizationMemberRead] = []
        for membership, user in rows:
            assignments = await self._authz_repo.get_user_role_assignments_with_roles(
                session, user.id
            )
            org_roles = sorted(
                {
                    role.name
                    for assignment, role in assignments
                    if assignment.organization_id == organization_id
                }
            )
            results.append(
                OrganizationMemberRead(
                    user_id=user.id,
                    email=user.email,
                    first_name=user.first_name,
                    last_name=user.last_name,
                    user_status=user.status,
                    membership_id=membership.id,
                    organization_id=membership.organization_id,
                    membership_status=membership.membership_status,
                    joined_at=membership.joined_at,
                    roles=org_roles,
                )
            )
        return results

    async def add_or_provision_member(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        payload: MemberInviteRequest,
    ) -> OrganizationMemberRead:
        """Controlled staff provisioning/membership assignment within one organization."""
        org = await self.get_organization(session, organization_id=organization_id)

        role_name = payload.role_name.strip().lower()
        role = await self._authz_repo.get_role_for_org(
            session, name=role_name, organization_id=org.id
        )
        if role is None:
            raise ResourceNotFoundError("Requested organization role does not exist.")
        if role.scope != RoleScope.ORGANIZATION.value:
            await self._audit.record_event(
                session,
                event_type="authz.privilege_escalation_denied",
                resource_type="organization_membership",
                resource_id=org.id,
                actor_user_id=actor.user_id,
                organization_id=org.id,
                metadata={"attempted_role": role.name},
            )
            await session.commit()
            raise AuthorizationError(
                "Only organization-scoped roles can be granted through organization provisioning."
            )

        user = await self._identity_repo.get_by_email(session, str(payload.email))
        if user is None:
            if not payload.first_name or not payload.last_name or not payload.temporary_password:
                raise BadRequestError(
                    "New user provisioning requires first_name, last_name, and temporary_password."
                )
            pw_hash = self._passwords.hash_password(payload.temporary_password)
            user = await self._identity_repo.create(
                session,
                email=str(payload.email),
                password_hash=pw_hash,
                first_name=payload.first_name,
                last_name=payload.last_name,
                phone_number=None,
                status=UserStatus.ACTIVE.value,
            )
            user.email_verified_at = datetime.now(tz=UTC)
            await session.flush()

        existing_membership = await self._org_repo.get_membership(
            session, user_id=user.id, organization_id=org.id
        )
        if existing_membership is not None:
            raise ConflictError("User already has a membership record in this organization.")

        membership = await self._org_repo.create_membership(
            session,
            user_id=user.id,
            organization_id=org.id,
            membership_status=MembershipStatus.ACTIVE,
        )
        await self._authz_repo.create_assignment(
            session,
            user_id=user.id,
            role_id=role.id,
            organization_id=org.id,
            assigned_by=actor.user_id,
        )
        await self._audit.record_event(
            session,
            event_type="organization.member_provisioned",
            resource_type="organization_membership",
            resource_id=membership.id,
            actor_user_id=actor.user_id,
            organization_id=org.id,
            metadata={"target_user_id": str(user.id), "role_name": role.name},
        )
        return OrganizationMemberRead(
            user_id=user.id,
            email=user.email,
            first_name=user.first_name,
            last_name=user.last_name,
            user_status=user.status,
            membership_id=membership.id,
            organization_id=org.id,
            membership_status=membership.membership_status,
            joined_at=membership.joined_at,
            roles=[role.name],
        )

    async def update_membership_status(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        target_user_id: UUID,
        new_status: MembershipStatus,
    ) -> OrganizationMemberRead:
        """Update membership status while preventing self-modification."""
        if target_user_id == actor.user_id:
            await self._audit.record_event(
                session,
                event_type="authz.self_membership_mutation_denied",
                resource_type="organization_membership",
                resource_id=target_user_id,
                actor_user_id=actor.user_id,
                organization_id=organization_id,
            )
            await session.commit()
            raise AuthorizationError("Users cannot modify their own organization membership.")

        membership = await self._org_repo.get_membership(
            session, user_id=target_user_id, organization_id=organization_id
        )
        if membership is None:
            raise ResourceNotFoundError("Organization membership not found.")

        user = await self._identity_repo.get_by_id(session, target_user_id)
        if user is None:
            raise ResourceNotFoundError("User not found.")

        previous_status = membership.membership_status
        membership.membership_status = new_status.value
        if new_status == MembershipStatus.ACTIVE and membership.joined_at is None:
            membership.joined_at = datetime.now(tz=UTC)
        if new_status in {MembershipStatus.SUSPENDED, MembershipStatus.REVOKED}:
            user.token_version += 1
        await session.flush()

        await self._audit.record_event(
            session,
            event_type="organization.membership_updated",
            resource_type="organization_membership",
            resource_id=membership.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={
                "target_user_id": str(target_user_id),
                "previous_status": previous_status,
                "new_status": new_status.value,
            },
        )
        assignments = await self._authz_repo.get_user_role_assignments_with_roles(session, user.id)
        org_roles = sorted(
            {
                role.name
                for assignment, role in assignments
                if assignment.organization_id == organization_id
            }
        )
        return OrganizationMemberRead(
            user_id=user.id,
            email=user.email,
            first_name=user.first_name,
            last_name=user.last_name,
            user_status=user.status,
            membership_id=membership.id,
            organization_id=organization_id,
            membership_status=membership.membership_status,
            joined_at=membership.joined_at,
            roles=org_roles,
        )
