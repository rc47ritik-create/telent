"""Organizations and memberships repository."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.models import User
from app.modules.organizations.models import (
    MembershipStatus,
    Organization,
    OrganizationMembership,
    OrganizationStatus,
)


def normalize_slug(slug: str) -> str:
    return slug.strip().lower()


class OrganizationRepository:
    """Persistence operations for Organization and OrganizationMembership."""

    async def get_by_id(self, session: AsyncSession, organization_id: UUID) -> Organization | None:
        stmt = select(Organization).where(Organization.id == organization_id)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_by_slug(self, session: AsyncSession, slug: str) -> Organization | None:
        stmt = select(Organization).where(Organization.slug == normalize_slug(slug))
        return (await session.execute(stmt)).scalar_one_or_none()

    async def create(
        self,
        session: AsyncSession,
        *,
        name: str,
        slug: str,
        status: OrganizationStatus = OrganizationStatus.ACTIVE,
    ) -> Organization:
        org = Organization(
            name=name.strip(),
            slug=normalize_slug(slug),
            status=status.value,
        )
        session.add(org)
        await session.flush()
        return org

    async def get_membership(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        organization_id: UUID,
    ) -> OrganizationMembership | None:
        stmt = select(OrganizationMembership).where(
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.organization_id == organization_id,
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def create_membership(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        organization_id: UUID,
        membership_status: MembershipStatus = MembershipStatus.ACTIVE,
    ) -> OrganizationMembership:
        joined = datetime.now(tz=UTC) if membership_status == MembershipStatus.ACTIVE else None
        membership = OrganizationMembership(
            user_id=user_id,
            organization_id=organization_id,
            membership_status=membership_status.value,
            joined_at=joined,
        )
        session.add(membership)
        await session.flush()
        return membership

    async def list_members_for_organization(
        self, session: AsyncSession, organization_id: UUID
    ) -> list[tuple[OrganizationMembership, User]]:
        stmt = (
            select(OrganizationMembership, User)
            .join(User, User.id == OrganizationMembership.user_id)
            .where(
                OrganizationMembership.organization_id == organization_id,
                User.deleted_at.is_(None),
            )
            .order_by(OrganizationMembership.created_at.asc())
        )
        return [(row[0], row[1]) for row in (await session.execute(stmt)).all()]
