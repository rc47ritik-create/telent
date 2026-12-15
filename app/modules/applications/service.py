"""Application domain service: duplicate-safe creation, status workflow, and assignments."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination import PageMeta
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConflictError,
    ResourceNotFoundError,
)
from app.modules.applications.filters import ApplicationFilterParams
from app.modules.applications.models import (
    Application,
    ApplicationStatus,
    ApplicationStatusHistory,
)
from app.modules.applications.repository import ApplicationRepository
from app.modules.applications.schemas import (
    ApplicationCreate,
    ApplicationListResponse,
    ApplicationRead,
    ApplicationStatusChangeRequest,
    ApplicationStatusHistoryRead,
    ApplicationUpdate,
)
from app.modules.audit.service import AuditService
from app.modules.authorization.constants import SystemRole
from app.modules.authorization.service import AuthorizationService, PrincipalContext
from app.modules.candidates.models import CandidateProfileStatus
from app.modules.candidates.service import CandidateService
from app.modules.jobs.models import JobStatus
from app.modules.jobs.service import JobService

ALLOWED_APPLICATION_TRANSITIONS: dict[ApplicationStatus, frozenset[ApplicationStatus]] = {
    ApplicationStatus.RECEIVED: frozenset(
        {ApplicationStatus.UNDER_REVIEW, ApplicationStatus.WITHDRAWN}
    ),
    ApplicationStatus.UNDER_REVIEW: frozenset(
        {
            ApplicationStatus.SHORTLISTED,
            ApplicationStatus.ON_HOLD,
            ApplicationStatus.REJECTED,
            ApplicationStatus.WITHDRAWN,
        }
    ),
    ApplicationStatus.SHORTLISTED: frozenset(
        {
            ApplicationStatus.ON_HOLD,
            ApplicationStatus.REJECTED,
            ApplicationStatus.HIRED,
            ApplicationStatus.WITHDRAWN,
        }
    ),
    ApplicationStatus.ON_HOLD: frozenset(
        {
            ApplicationStatus.UNDER_REVIEW,
            ApplicationStatus.SHORTLISTED,
            ApplicationStatus.REJECTED,
            ApplicationStatus.WITHDRAWN,
        }
    ),
    ApplicationStatus.REJECTED: frozenset(),
    ApplicationStatus.WITHDRAWN: frozenset(),
    ApplicationStatus.HIRED: frozenset(),
}

REOPENABLE_TERMINAL_STATUSES: frozenset[ApplicationStatus] = frozenset(
    {ApplicationStatus.REJECTED, ApplicationStatus.WITHDRAWN}
)
ACTIVE_APPLICATION_EXCLUSIONS: frozenset[str] = frozenset(
    {ApplicationStatus.REJECTED.value, ApplicationStatus.WITHDRAWN.value}
)


def validate_application_transition(
    current: ApplicationStatus,
    target: ApplicationStatus,
    *,
    reopen: bool = False,
    can_reopen: bool = False,
) -> bool:
    """Validate centralized application workflow transition.

    Returns True when the transition represents an authorized administrative reopen.
    """
    if current == target:
        raise ConflictError(f"Application is already in '{current.value}' status.")

    if current in REOPENABLE_TERMINAL_STATUSES and target == ApplicationStatus.UNDER_REVIEW:
        if not reopen:
            raise ConflictError(
                f"Cannot transition from terminal '{current.value}' status without reopen=true."
            )
        if not can_reopen:
            raise AuthorizationError(
                "Only organization administrators or platform administrators "
                "can reopen closed applications."
            )
        return True

    if current == ApplicationStatus.HIRED:
        raise ConflictError("Applications in 'hired' status are terminal and cannot transition.")

    allowed = ALLOWED_APPLICATION_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise ConflictError(
            f"Invalid application status transition from '{current.value}' to '{target.value}'."
        )
    return False


class ApplicationService:
    """Business logic for tenant-scoped job applications, workflow history, and assignments."""

    def __init__(
        self,
        *,
        app_repo: ApplicationRepository | None = None,
        job_service: JobService | None = None,
        candidate_service: CandidateService | None = None,
        authz_service: AuthorizationService | None = None,
        audit_service: AuditService | None = None,
    ) -> None:
        self._repo = app_repo or ApplicationRepository()
        self._job_service = job_service or JobService()
        self._candidate_service = candidate_service or CandidateService()
        self._authz_service = authz_service or AuthorizationService()
        self._audit = audit_service or AuditService()

    async def _validate_assignee_in_org(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        user_id: UUID,
        allowed_roles: set[str],
        role_label: str,
    ) -> None:
        target_principal = await self._authz_service.get_active_principal_by_user_id(
            session, user_id=user_id, label=role_label
        )
        if organization_id not in target_principal.memberships:
            raise BadRequestError(
                f"Target {role_label} must hold an active membership in this organization."
            )
        if not any(target_principal.has_org_role(organization_id, role) for role in allowed_roles):
            raise BadRequestError(
                f"Target user does not hold an authorized {role_label} role in this organization."
            )

    async def create_application(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        payload: ApplicationCreate,
    ) -> ApplicationRead:
        """Create an application linking an active candidate to an open job in org scope."""
        job = await self._job_service.get_job_entity_in_org(
            session, organization_id=organization_id, job_id=payload.job_id
        )
        if job.status != JobStatus.OPEN.value:
            raise BadRequestError(
                f"Applications can only be submitted to open jobs (current status: '{job.status}')."
            )

        candidate = await self._candidate_service.get_candidate_entity_in_org(
            session, organization_id=organization_id, candidate_id=payload.candidate_id
        )
        if candidate.profile_status != CandidateProfileStatus.ACTIVE.value:
            raise BadRequestError(
                "Applications cannot be created for non-active candidate profiles."
            )

        prior = await self._repo.find_for_job_and_candidate(
            session,
            organization_id=organization_id,
            job_id=payload.job_id,
            candidate_id=payload.candidate_id,
        )
        active_prior = [a for a in prior if a.status not in ACTIVE_APPLICATION_EXCLUSIONS]
        if active_prior:
            raise ConflictError("An active application already exists for this candidate and job.")
        if prior and not payload.allow_reapplication:
            raise ConflictError(
                "A prior withdrawn or rejected application exists for this candidate and job; "
                "set allow_reapplication=true to submit a new application."
            )

        if payload.assigned_recruiter_id is not None:
            await self._validate_assignee_in_org(
                session,
                organization_id=organization_id,
                user_id=payload.assigned_recruiter_id,
                allowed_roles={
                    SystemRole.RECRUITER.value,
                    SystemRole.ORGANIZATION_ADMIN.value,
                },
                role_label="recruiter",
            )
        if payload.assigned_hr_id is not None:
            await self._validate_assignee_in_org(
                session,
                organization_id=organization_id,
                user_id=payload.assigned_hr_id,
                allowed_roles={
                    SystemRole.HR_MANAGER.value,
                    SystemRole.ORGANIZATION_ADMIN.value,
                },
                role_label="HR manager",
            )

        now = datetime.now(tz=UTC)
        application = Application(
            organization_id=organization_id,
            job_id=payload.job_id,
            candidate_id=payload.candidate_id,
            reference_number=f"APP-{uuid4().hex[:10].upper()}",
            source=payload.source.value,
            status=ApplicationStatus.RECEIVED.value,
            assigned_recruiter_id=payload.assigned_recruiter_id,
            assigned_hr_id=payload.assigned_hr_id,
            applied_at=now,
            last_status_changed_at=now,
            internal_remarks=payload.internal_remarks,
            created_by_user_id=actor.user_id,
        )
        try:
            await self._repo.create(session, application)
        except IntegrityError as exc:
            raise ConflictError(
                "An active application already exists for this candidate and job."
            ) from exc

        await self._repo.add_history_entry(
            session,
            ApplicationStatusHistory(
                organization_id=organization_id,
                application_id=application.id,
                previous_status=None,
                new_status=ApplicationStatus.RECEIVED.value,
                changed_by_user_id=actor.user_id,
                changed_at=now,
                reason="Application submitted",
                comment=payload.internal_remarks,
                is_reopen=False,
            ),
        )

        await self._audit.record_event(
            session,
            event_type="application.created",
            resource_type="application",
            resource_id=application.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={
                "job_id": str(application.job_id),
                "candidate_id": str(application.candidate_id),
                "reference_number": application.reference_number,
                "source": application.source,
            },
        )
        return ApplicationRead.model_validate(application)

    async def get_application(
        self, session: AsyncSession, *, organization_id: UUID, application_id: UUID
    ) -> ApplicationRead:
        application = await self._repo.get_by_id(
            session, organization_id=organization_id, application_id=application_id
        )
        if application is None:
            raise ResourceNotFoundError("Application not found.")
        return ApplicationRead.model_validate(application)

    async def get_application_entity_in_org(
        self, session: AsyncSession, *, organization_id: UUID, application_id: UUID
    ) -> Application:
        application = await self._repo.get_by_id(
            session, organization_id=organization_id, application_id=application_id
        )
        if application is None:
            raise ResourceNotFoundError("Application not found.")
        return application

    async def list_applications(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        filters: ApplicationFilterParams,
    ) -> ApplicationListResponse:
        items, total = await self._repo.list_applications(
            session, organization_id=organization_id, filters=filters
        )
        reads = [ApplicationRead.model_validate(item) for item in items]
        meta = PageMeta(
            total=total,
            limit=filters.limit,
            offset=filters.offset,
            has_more=(filters.offset + len(reads)) < total,
        )
        return ApplicationListResponse(items=reads, meta=meta)

    async def update_application(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        application_id: UUID,
        payload: ApplicationUpdate,
    ) -> ApplicationRead:
        application = await self._repo.get_by_id_for_update(
            session, organization_id=organization_id, application_id=application_id
        )
        if application is None:
            raise ResourceNotFoundError("Application not found.")

        updates = payload.model_dump(exclude_unset=True)
        if not updates:
            return ApplicationRead.model_validate(application)

        if "source" in updates:
            if updates["source"] is None:
                raise ConflictError("Field 'source' cannot be null.")
            application.source = updates["source"].value
        if "internal_remarks" in updates:
            application.internal_remarks = updates["internal_remarks"]

        await session.flush()
        await session.refresh(application)
        await self._audit.record_event(
            session,
            event_type="application.updated",
            resource_type="application",
            resource_id=application.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"changed_fields": list(updates.keys())},
        )
        return ApplicationRead.model_validate(application)

    async def transition_status(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        application_id: UUID,
        payload: ApplicationStatusChangeRequest,
    ) -> ApplicationRead:
        """Transition an application's status atomically with row lock and immutable history."""
        application = await self._repo.get_by_id_for_update(
            session, organization_id=organization_id, application_id=application_id
        )
        if application is None:
            raise ResourceNotFoundError("Application not found.")

        current_status = ApplicationStatus(application.status)
        can_reopen = actor.is_platform_admin or actor.has_org_role(
            organization_id, SystemRole.ORGANIZATION_ADMIN.value
        )
        is_reopen = validate_application_transition(
            current_status,
            payload.status,
            reopen=payload.reopen,
            can_reopen=can_reopen,
        )

        now = datetime.now(tz=UTC)
        application.status = payload.status.value
        application.last_status_changed_at = now
        await session.flush()
        await session.refresh(application)

        await self._repo.add_history_entry(
            session,
            ApplicationStatusHistory(
                organization_id=organization_id,
                application_id=application.id,
                previous_status=current_status.value,
                new_status=payload.status.value,
                changed_by_user_id=actor.user_id,
                changed_at=now,
                reason=payload.reason,
                comment=payload.comment,
                is_reopen=is_reopen,
            ),
        )

        await self._audit.record_event(
            session,
            event_type="application.status_changed",
            resource_type="application",
            resource_id=application.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={
                "previous_status": current_status.value,
                "new_status": payload.status.value,
                "reason": payload.reason,
                "is_reopen": is_reopen,
            },
        )
        return ApplicationRead.model_validate(application)

    async def assign_recruiter(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        application_id: UUID,
        target_user_id: UUID | None,
    ) -> ApplicationRead:
        """Assign or unassign a recruiter belonging to the same organization."""
        application = await self._repo.get_by_id_for_update(
            session, organization_id=organization_id, application_id=application_id
        )
        if application is None:
            raise ResourceNotFoundError("Application not found.")

        if target_user_id is not None:
            await self._validate_assignee_in_org(
                session,
                organization_id=organization_id,
                user_id=target_user_id,
                allowed_roles={
                    SystemRole.RECRUITER.value,
                    SystemRole.ORGANIZATION_ADMIN.value,
                },
                role_label="recruiter",
            )

        application.assigned_recruiter_id = target_user_id
        await session.flush()
        await session.refresh(application)

        await self._audit.record_event(
            session,
            event_type=(
                "application.recruiter_assigned"
                if target_user_id is not None
                else "application.recruiter_unassigned"
            ),
            resource_type="application",
            resource_id=application.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"assigned_recruiter_id": str(target_user_id) if target_user_id else None},
        )
        return ApplicationRead.model_validate(application)

    async def assign_hr(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        application_id: UUID,
        target_user_id: UUID | None,
    ) -> ApplicationRead:
        """Assign or unassign an HR manager belonging to the same organization."""
        application = await self._repo.get_by_id_for_update(
            session, organization_id=organization_id, application_id=application_id
        )
        if application is None:
            raise ResourceNotFoundError("Application not found.")

        if target_user_id is not None:
            await self._validate_assignee_in_org(
                session,
                organization_id=organization_id,
                user_id=target_user_id,
                allowed_roles={
                    SystemRole.HR_MANAGER.value,
                    SystemRole.ORGANIZATION_ADMIN.value,
                },
                role_label="HR manager",
            )

        application.assigned_hr_id = target_user_id
        await session.flush()
        await session.refresh(application)

        await self._audit.record_event(
            session,
            event_type=(
                "application.hr_assigned"
                if target_user_id is not None
                else "application.hr_unassigned"
            ),
            resource_type="application",
            resource_id=application.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"assigned_hr_id": str(target_user_id) if target_user_id else None},
        )
        return ApplicationRead.model_validate(application)

    async def list_history(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        application_id: UUID,
    ) -> list[ApplicationStatusHistoryRead]:
        """Return immutable chronological status transition history for an application."""
        application = await self._repo.get_by_id(
            session, organization_id=organization_id, application_id=application_id
        )
        if application is None:
            raise ResourceNotFoundError("Application not found.")
        entries = await self._repo.list_history(
            session, organization_id=organization_id, application_id=application_id
        )
        return [ApplicationStatusHistoryRead.model_validate(e) for e in entries]

    async def list_history_for_applications(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        application_ids: list[UUID],
    ) -> dict[UUID, list[ApplicationStatusHistoryRead]]:
        raw = await self._repo.list_history_for_applications(
            session, organization_id=organization_id, application_ids=application_ids
        )
        return {
            aid: [ApplicationStatusHistoryRead.model_validate(e) for e in entries]
            for aid, entries in raw.items()
        }

    async def aggregate_job_statistics(
        self, session: AsyncSession, *, organization_id: UUID, job_id: UUID
    ) -> tuple[dict[str, int], int, int, int, datetime | None]:
        return await self._repo.aggregate_job_statistics(
            session, organization_id=organization_id, job_id=job_id
        )

    async def count_applications_by_status(
        self, session: AsyncSession, *, organization_id: UUID
    ) -> tuple[dict[str, int], int]:
        return await self._repo.count_applications_by_status(
            session, organization_id=organization_id
        )

    async def count_for_candidate(
        self, session: AsyncSession, organization_id: UUID, candidate_id: UUID
    ) -> int:
        return await self._repo.count_for_candidate(
            session, organization_id=organization_id, candidate_id=candidate_id
        )
