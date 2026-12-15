"""Tenant-scoped SQLAlchemy repository for candidate profiles."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import asc, column, desc, exists, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.candidates.filters import (
    CandidateFilterParams,
    CandidateSortField,
    CandidateSortOrder,
)
from app.modules.candidates.models import Candidate, CandidateProfileStatus


def escape_like_pattern(value: str) -> str:
    """Escape LIKE/ILIKE wildcard characters to treat user input literally."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class CandidateRepository:
    """Persistence layer enforcing strict organization scoping for Candidates."""

    async def get_by_id(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        candidate_id: UUID,
        include_deleted: bool = False,
    ) -> Candidate | None:
        conditions: list[Any] = [
            Candidate.id == candidate_id,
            Candidate.organization_id == organization_id,
        ]
        if not include_deleted:
            conditions.append(Candidate.deleted_at.is_(None))
        stmt = select(Candidate).where(*conditions)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_by_id_for_update(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        candidate_id: UUID,
        include_deleted: bool = False,
    ) -> Candidate | None:
        conditions: list[Any] = [
            Candidate.id == candidate_id,
            Candidate.organization_id == organization_id,
        ]
        if not include_deleted:
            conditions.append(Candidate.deleted_at.is_(None))
        stmt = select(Candidate).where(*conditions).with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_active_by_email(
        self, session: AsyncSession, *, organization_id: UUID, email: str
    ) -> Candidate | None:
        stmt = select(Candidate).where(
            Candidate.organization_id == organization_id,
            func.lower(Candidate.email) == email.strip().lower(),
            Candidate.deleted_at.is_(None),
            Candidate.anonymized_at.is_(None),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def find_active_by_phone(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        normalized_phone: str,
        exclude_candidate_id: UUID | None = None,
    ) -> list[Candidate]:
        digits_only = normalized_phone.lstrip("+")
        variants = {normalized_phone, digits_only, f"+{digits_only}"}
        conditions: list[Any] = [
            Candidate.organization_id == organization_id,
            Candidate.normalized_phone.in_(variants),
            Candidate.deleted_at.is_(None),
            Candidate.anonymized_at.is_(None),
        ]
        if exclude_candidate_id is not None:
            conditions.append(Candidate.id != exclude_candidate_id)
        stmt = select(Candidate).where(*conditions).order_by(Candidate.created_at.desc())
        return list((await session.execute(stmt)).scalars().all())

    async def create(self, session: AsyncSession, candidate: Candidate) -> Candidate:
        session.add(candidate)
        await session.flush()
        return candidate

    async def list_candidates(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        filters: CandidateFilterParams,
    ) -> tuple[list[Candidate], int]:
        conditions: list[Any] = [Candidate.organization_id == organization_id]

        if not filters.include_deleted and filters.profile_status not in {
            CandidateProfileStatus.ARCHIVED,
            CandidateProfileStatus.ANONYMIZED,
        }:
            conditions.append(Candidate.deleted_at.is_(None))

        if filters.profile_status is not None:
            conditions.append(Candidate.profile_status == filters.profile_status.value)

        if filters.source is not None:
            conditions.append(Candidate.source == filters.source.value)

        if filters.email:
            escaped_email = f"%{escape_like_pattern(filters.email.strip().lower())}%"
            conditions.append(func.lower(Candidate.email).like(escaped_email, escape="\\"))

        if filters.location:
            escaped_loc = f"%{escape_like_pattern(filters.location.strip())}%"
            conditions.append(
                or_(
                    Candidate.current_location.ilike(escaped_loc, escape="\\"),
                    Candidate.city.ilike(escaped_loc, escape="\\"),
                    Candidate.state.ilike(escaped_loc, escape="\\"),
                    Candidate.country.ilike(escaped_loc, escape="\\"),
                )
            )

        if filters.skill:
            normalized_skill = filters.skill.strip().lower()
            primary_elem = func.jsonb_array_elements_text(Candidate.primary_skills).table_valued(
                "value"
            )
            secondary_elem = func.jsonb_array_elements_text(
                Candidate.secondary_skills
            ).table_valued("value")
            conditions.append(
                or_(
                    exists(
                        select(literal(1))
                        .select_from(primary_elem)
                        .where(func.lower(column("value")) == normalized_skill)
                    ),
                    exists(
                        select(literal(1))
                        .select_from(secondary_elem)
                        .where(func.lower(column("value")) == normalized_skill)
                    ),
                )
            )

        if filters.min_experience_months is not None:
            conditions.append(Candidate.total_experience_months >= filters.min_experience_months)
        if filters.max_experience_months is not None:
            conditions.append(Candidate.total_experience_months <= filters.max_experience_months)
        if filters.highest_education:
            escaped_edu = f"%{escape_like_pattern(filters.highest_education.strip())}%"
            conditions.append(Candidate.highest_education.ilike(escaped_edu, escape="\\"))
        if filters.created_from is not None:
            conditions.append(Candidate.created_at >= filters.created_from)
        if filters.created_to is not None:
            conditions.append(Candidate.created_at <= filters.created_to)
        if filters.search:
            escaped = f"%{escape_like_pattern(filters.search.strip())}%"
            conditions.append(
                or_(
                    Candidate.first_name.ilike(escaped, escape="\\"),
                    Candidate.last_name.ilike(escaped, escape="\\"),
                    func.concat(Candidate.first_name, " ", Candidate.last_name).ilike(
                        escaped, escape="\\"
                    ),
                    Candidate.email.ilike(escaped, escape="\\"),
                    Candidate.headline.ilike(escaped, escape="\\"),
                    Candidate.current_title.ilike(escaped, escape="\\"),
                    Candidate.current_employer.ilike(escaped, escape="\\"),
                )
            )

        sort_columns = {
            CandidateSortField.CREATED_AT: Candidate.created_at,
            CandidateSortField.UPDATED_AT: Candidate.updated_at,
            CandidateSortField.LAST_NAME: Candidate.last_name,
            CandidateSortField.FIRST_NAME: Candidate.first_name,
            CandidateSortField.TOTAL_EXPERIENCE_MONTHS: Candidate.total_experience_months,
            CandidateSortField.PROFILE_STATUS: Candidate.profile_status,
        }
        sort_col = sort_columns[filters.sort_by]
        order_expr = (
            asc(sort_col) if filters.sort_order == CandidateSortOrder.ASC else desc(sort_col)
        )

        stmt = (
            select(Candidate)
            .where(*conditions)
            .order_by(order_expr, Candidate.id.asc())
            .limit(filters.limit)
            .offset(filters.offset)
        )
        count_stmt = select(func.count(Candidate.id)).where(*conditions)

        items = list((await session.execute(stmt)).scalars().all())
        total = int((await session.execute(count_stmt)).scalar_one())
        return items, total

    async def count_candidates_summary(
        self, session: AsyncSession, *, organization_id: UUID
    ) -> tuple[int, int]:
        """Return (total_non_deleted_or_anonymized_count, active_count) for org statistics."""
        total_stmt = select(func.count(Candidate.id)).where(
            Candidate.organization_id == organization_id,
            Candidate.deleted_at.is_(None),
        )
        active_stmt = select(func.count(Candidate.id)).where(
            Candidate.organization_id == organization_id,
            Candidate.profile_status == CandidateProfileStatus.ACTIVE.value,
            Candidate.deleted_at.is_(None),
        )
        total_val = int((await session.execute(total_stmt)).scalar_one())
        active_val = int((await session.execute(active_stmt)).scalar_one())
        return total_val, active_val
