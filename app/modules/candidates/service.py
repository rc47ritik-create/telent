"""Candidate profile domain service: CRUD, duplicate checks, soft delete, and anonymization."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination import PageMeta
from app.core.exceptions import BadRequestError, ConflictError, ResourceNotFoundError
from app.modules.audit.service import AuditService
from app.modules.authorization.service import PrincipalContext
from app.modules.candidates.filters import CandidateFilterParams
from app.modules.candidates.models import Candidate, CandidateProfileStatus
from app.modules.candidates.repository import CandidateRepository
from app.modules.candidates.schemas import (
    CandidateCreate,
    CandidateDeleteResponse,
    CandidateDuplicateCheckResponse,
    CandidateListResponse,
    CandidateRead,
    CandidateUpdate,
    normalize_candidate_email,
    normalize_phone_number,
)


class ApplicationCounterProtocol(Protocol):
    """Port for counting applications linked to a candidate without importing applications ORM."""

    async def __call__(
        self, session: AsyncSession, *, organization_id: UUID, candidate_id: UUID
    ) -> int: ...


async def _default_zero_applications(
    _session: AsyncSession, *, organization_id: UUID, candidate_id: UUID
) -> int:
    _ = (organization_id, candidate_id)
    return 0


class CandidateService:
    """Business logic for reusable tenant-scoped candidate profiles."""

    def __init__(
        self,
        *,
        candidate_repo: CandidateRepository | None = None,
        audit_service: AuditService | None = None,
        application_counter: ApplicationCounterProtocol | None = None,
    ) -> None:
        self._repo = candidate_repo or CandidateRepository()
        self._audit = audit_service or AuditService()
        self._count_applications = application_counter or _default_zero_applications

    async def create_candidate(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        payload: CandidateCreate,
    ) -> CandidateRead:
        """Create a candidate profile, preventing active email duplicates in the organization."""
        normalized_email = normalize_candidate_email(payload.email)
        existing = await self._repo.get_active_by_email(
            session, organization_id=organization_id, email=normalized_email
        )
        if existing is not None:
            raise ConflictError(
                "An active candidate with this email already exists in the organization."
            )

        display_phone, normalized_phone = normalize_phone_number(payload.phone_number)
        phone_matches: list[Candidate] = []
        if normalized_phone is not None:
            phone_matches = await self._repo.find_active_by_phone(
                session, organization_id=organization_id, normalized_phone=normalized_phone
            )

        candidate = Candidate(
            organization_id=organization_id,
            first_name=payload.first_name,
            last_name=payload.last_name,
            email=normalized_email,
            phone_number=display_phone,
            normalized_phone=normalized_phone,
            current_location=payload.current_location,
            city=payload.city,
            state=payload.state,
            country=payload.country,
            headline=payload.headline,
            current_title=payload.current_title,
            current_employer=payload.current_employer,
            total_experience_months=payload.total_experience_months,
            highest_education=payload.highest_education,
            primary_skills=payload.primary_skills,
            secondary_skills=payload.secondary_skills,
            certifications=payload.certifications,
            portfolio_url=payload.portfolio_url,
            linkedin_url=payload.linkedin_url,
            github_url=payload.github_url,
            source=payload.source.value,
            profile_status=CandidateProfileStatus.ACTIVE.value,
            created_by_user_id=actor.user_id,
        )
        try:
            await self._repo.create(session, candidate)
        except IntegrityError as exc:
            raise ConflictError(
                "An active candidate with this email already exists in the organization."
            ) from exc

        await self._audit.record_event(
            session,
            event_type="candidate.created",
            resource_type="candidate",
            resource_id=candidate.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={
                "source": candidate.source,
                "potential_phone_duplicate": bool(phone_matches),
            },
        )
        read = CandidateRead.model_validate(candidate)
        return read.model_copy(update={"potential_phone_duplicate": bool(phone_matches)})

    async def get_candidate(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        candidate_id: UUID,
        include_deleted: bool = False,
    ) -> CandidateRead:
        """Retrieve a candidate profile scoped strictly to the authorized organization."""
        candidate = await self._repo.get_by_id(
            session,
            organization_id=organization_id,
            candidate_id=candidate_id,
            include_deleted=include_deleted,
        )
        if candidate is None:
            raise ResourceNotFoundError("Candidate not found.")
        return CandidateRead.model_validate(candidate)

    async def get_candidate_entity_in_org(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        candidate_id: UUID,
        include_deleted: bool = False,
    ) -> Candidate:
        """Public cross-module accessor returning verified Candidate ORM entity in tenant scope."""
        candidate = await self._repo.get_by_id(
            session,
            organization_id=organization_id,
            candidate_id=candidate_id,
            include_deleted=include_deleted,
        )
        if candidate is None:
            raise ResourceNotFoundError("Candidate not found.")
        return candidate

    async def list_candidates(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        filters: CandidateFilterParams,
    ) -> CandidateListResponse:
        """Search, filter, sort, and paginate candidates inside the authorized organization."""
        items, total = await self._repo.list_candidates(
            session, organization_id=organization_id, filters=filters
        )
        reads = [CandidateRead.model_validate(item) for item in items]
        meta = PageMeta(
            total=total,
            limit=filters.limit,
            offset=filters.offset,
            has_more=(filters.offset + len(reads)) < total,
        )
        return CandidateListResponse(items=reads, meta=meta)

    async def update_candidate(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        candidate_id: UUID,
        payload: CandidateUpdate,
    ) -> CandidateRead:
        """Update a non-anonymized, active candidate profile."""
        candidate = await self._repo.get_by_id_for_update(
            session,
            organization_id=organization_id,
            candidate_id=candidate_id,
            include_deleted=False,
        )
        if candidate is None:
            raise ResourceNotFoundError("Candidate not found.")
        if candidate.profile_status != CandidateProfileStatus.ACTIVE.value:
            raise ConflictError("Only active candidate profiles can be updated.")

        updates = payload.model_dump(exclude_unset=True)
        if not updates:
            return CandidateRead.model_validate(candidate)

        non_nullable = {
            "first_name",
            "last_name",
            "email",
            "primary_skills",
            "secondary_skills",
            "certifications",
            "source",
        }
        for field_name in non_nullable:
            if field_name in updates and updates[field_name] is None:
                raise ConflictError(f"Field '{field_name}' cannot be null.")

        if "email" in updates:
            new_email = normalize_candidate_email(updates["email"])
            if new_email != candidate.email:
                duplicate = await self._repo.get_active_by_email(
                    session, organization_id=organization_id, email=new_email
                )
                if duplicate is not None and duplicate.id != candidate.id:
                    raise ConflictError(
                        "An active candidate with this email already exists in the organization."
                    )
            updates["email"] = new_email

        potential_phone_dup = False
        if "phone_number" in updates:
            display_phone, normalized_phone = normalize_phone_number(updates["phone_number"])
            updates["phone_number"] = display_phone
            updates["normalized_phone"] = normalized_phone
            if normalized_phone is not None:
                phone_matches = await self._repo.find_active_by_phone(
                    session,
                    organization_id=organization_id,
                    normalized_phone=normalized_phone,
                    exclude_candidate_id=candidate.id,
                )
                potential_phone_dup = bool(phone_matches)

        changed_fields: list[str] = []
        for field_name, val in updates.items():
            serialized_val = val.value if hasattr(val, "value") else val
            setattr(candidate, field_name, serialized_val)
            changed_fields.append(field_name)

        try:
            await session.flush()
            await session.refresh(candidate)
        except IntegrityError as exc:
            raise ConflictError(
                "Candidate update conflicts with an existing active email in the organization."
            ) from exc

        await self._audit.record_event(
            session,
            event_type="candidate.updated",
            resource_type="candidate",
            resource_id=candidate.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"changed_fields": changed_fields},
        )
        read = CandidateRead.model_validate(candidate)
        return read.model_copy(update={"potential_phone_duplicate": potential_phone_dup})

    async def find_potential_duplicates(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        email: str | None = None,
        phone_number: str | None = None,
    ) -> CandidateDuplicateCheckResponse:
        """Check within the authorized organization for duplicate email or phone signals."""
        if (email is None or not email.strip()) and (
            phone_number is None or not phone_number.strip()
        ):
            raise BadRequestError("Provide at least an email or phone_number to check duplicates.")

        email_matches: list[Candidate] = []
        if email and email.strip():
            found_email = await self._repo.get_active_by_email(
                session, organization_id=organization_id, email=normalize_candidate_email(email)
            )
            if found_email is not None:
                email_matches.append(found_email)

        phone_matches: list[Candidate] = []
        if phone_number and phone_number.strip():
            try:
                _, normalized_phone = normalize_phone_number(phone_number)
            except ValueError as exc:
                raise BadRequestError(str(exc)) from exc
            if normalized_phone is not None:
                phone_matches = await self._repo.find_active_by_phone(
                    session, organization_id=organization_id, normalized_phone=normalized_phone
                )

        return CandidateDuplicateCheckResponse(
            organization_id=organization_id,
            email_matches=[CandidateRead.model_validate(c) for c in email_matches],
            phone_matches=[CandidateRead.model_validate(c) for c in phone_matches],
            has_exact_email_duplicate=bool(email_matches),
            has_potential_phone_duplicate=bool(phone_matches),
        )

    async def delete_or_anonymize_candidate(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        candidate_id: UUID,
    ) -> CandidateDeleteResponse:
        """Soft-delete candidate if no applications exist, or perform controlled anonymization."""
        candidate = await self._repo.get_by_id_for_update(
            session,
            organization_id=organization_id,
            candidate_id=candidate_id,
            include_deleted=True,
        )
        if candidate is None:
            raise ResourceNotFoundError("Candidate not found.")
        if candidate.profile_status == CandidateProfileStatus.ANONYMIZED.value:
            raise ConflictError("Candidate profile has already been anonymized.")
        if candidate.deleted_at is not None:
            raise ConflictError("Candidate profile has already been deleted.")

        app_count = await self._count_applications(
            session, organization_id=organization_id, candidate_id=candidate.id
        )
        now = datetime.now(tz=UTC)

        if app_count == 0:
            candidate.deleted_at = now
            candidate.profile_status = CandidateProfileStatus.ARCHIVED.value
            await session.flush()
            await self._audit.record_event(
                session,
                event_type="candidate.deleted",
                resource_type="candidate",
                resource_id=candidate.id,
                actor_user_id=actor.user_id,
                organization_id=organization_id,
                metadata={"action": "soft_deleted", "retained_applications_count": 0},
            )
            return CandidateDeleteResponse(
                candidate_id=candidate.id,
                organization_id=organization_id,
                action="soft_deleted",
                profile_status=CandidateProfileStatus.ARCHIVED,
                retained_applications_count=0,
                message="Candidate profile soft-deleted.",
            )

        # Retain candidate row ID, non-PII professional summary, and history while scrubbing PII.
        candidate.first_name = "Anonymized"
        candidate.last_name = "Candidate"
        candidate.email = f"anonymized-{candidate.id}@anonymized.invalid"
        candidate.phone_number = None
        candidate.normalized_phone = None
        candidate.current_location = None
        candidate.city = None
        candidate.state = None
        candidate.country = None
        candidate.headline = None
        candidate.current_title = None
        candidate.current_employer = None
        candidate.portfolio_url = None
        candidate.linkedin_url = None
        candidate.github_url = None
        candidate.profile_status = CandidateProfileStatus.ANONYMIZED.value
        candidate.anonymized_at = now
        candidate.deleted_at = now
        await session.flush()

        await self._audit.record_event(
            session,
            event_type="candidate.anonymized",
            resource_type="candidate",
            resource_id=candidate.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"action": "anonymized", "retained_applications_count": app_count},
        )
        return CandidateDeleteResponse(
            candidate_id=candidate.id,
            organization_id=organization_id,
            action="anonymized",
            profile_status=CandidateProfileStatus.ANONYMIZED,
            retained_applications_count=app_count,
            message=(
                "Candidate PII anonymized while retaining application and recruitment history."
            ),
        )

    async def count_candidates_summary(
        self, session: AsyncSession, *, organization_id: UUID
    ) -> tuple[int, int]:
        """Return (total_non_deleted_candidates, active_candidates) in org scope."""
        return await self._repo.count_candidates_summary(session, organization_id=organization_id)
