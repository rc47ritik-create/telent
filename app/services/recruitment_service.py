"""Cross-module recruitment coordination service for timelines and aggregated statistics."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.applications.filters import ApplicationFilterParams
from app.modules.applications.schemas import OrganizationRecruitmentStatisticsResponse
from app.modules.applications.service import ApplicationService
from app.modules.candidates.schemas import (
    CandidateApplicationHistoryItem,
    CandidateHistoryResponse,
    CandidateStatusTransitionSummary,
)
from app.modules.candidates.service import CandidateService
from app.modules.jobs.models import JobStatus
from app.modules.jobs.schemas import JobStatisticsResponse
from app.modules.jobs.service import JobService


class RecruitmentStatisticsService:
    """Coordinates cross-module read models (statistics & candidate timelines) cleanly."""

    def __init__(
        self,
        *,
        job_service: JobService,
        candidate_service: CandidateService,
        application_service: ApplicationService,
    ) -> None:
        self._jobs = job_service
        self._candidates = candidate_service
        self._applications = application_service

    async def get_job_statistics(
        self, session: AsyncSession, *, organization_id: UUID, job_id: UUID
    ) -> JobStatisticsResponse:
        """Aggregate application pipeline statistics for a single tenant-scoped job."""
        job = await self._jobs.get_job_entity_in_org(
            session, organization_id=organization_id, job_id=job_id
        )
        (
            status_counts,
            total,
            assigned_count,
            unassigned_count,
            last_applied,
        ) = await self._applications.aggregate_job_statistics(
            session, organization_id=organization_id, job_id=job.id
        )
        return JobStatisticsResponse(
            job_id=job.id,
            organization_id=organization_id,
            job_code=job.job_code,
            title=job.title,
            status=JobStatus(job.status),
            openings_count=job.openings_count,
            total_applications=total,
            status_counts=status_counts,
            assigned_applications=assigned_count,
            unassigned_applications=unassigned_count,
            last_application_at=last_applied,
        )

    async def get_organization_statistics(
        self, session: AsyncSession, *, organization_id: UUID
    ) -> OrganizationRecruitmentStatisticsResponse:
        """Aggregate organization-wide job, candidate, and application pipeline statistics."""
        jobs_by_status = await self._jobs.count_jobs_by_status(
            session, organization_id=organization_id
        )
        total_jobs = sum(jobs_by_status.values())
        total_candidates, active_candidates = await self._candidates.count_candidates_summary(
            session, organization_id=organization_id
        )
        apps_by_status, total_apps = await self._applications.count_applications_by_status(
            session, organization_id=organization_id
        )
        return OrganizationRecruitmentStatisticsResponse(
            organization_id=organization_id,
            total_jobs=total_jobs,
            jobs_by_status=jobs_by_status,
            total_candidates=total_candidates,
            active_candidates=active_candidates,
            total_applications=total_apps,
            applications_by_status=apps_by_status,
        )

    async def get_candidate_history(
        self, session: AsyncSession, *, organization_id: UUID, candidate_id: UUID
    ) -> CandidateHistoryResponse:
        """Assemble full application and status transition timeline for a candidate in org scope."""
        candidate = await self._candidates.get_candidate(
            session,
            organization_id=organization_id,
            candidate_id=candidate_id,
            include_deleted=True,
        )
        apps_page = await self._applications.list_applications(
            session,
            organization_id=organization_id,
            filters=ApplicationFilterParams(candidate_id=candidate_id, limit=100, offset=0),
        )
        history_map = await self._applications.list_history_for_applications(
            session,
            organization_id=organization_id,
            application_ids=[a.id for a in apps_page.items],
        )

        # Fetch job codes/titles per distinct job_id cleanly via JobService
        job_meta: dict[UUID, tuple[str, str]] = {}
        for app_item in apps_page.items:
            if app_item.job_id not in job_meta:
                job_obj = await self._jobs.get_job_entity_in_org(
                    session, organization_id=organization_id, job_id=app_item.job_id
                )
                job_meta[app_item.job_id] = (job_obj.job_code, job_obj.title)

        timeline_items: list[CandidateApplicationHistoryItem] = []
        for app_item in apps_page.items:
            job_code, job_title = job_meta.get(app_item.job_id, (None, None))
            transitions = [
                CandidateStatusTransitionSummary(
                    id=h.id,
                    previous_status=h.previous_status.value if h.previous_status else None,
                    new_status=h.new_status.value,
                    changed_by_user_id=h.changed_by_user_id,
                    changed_at=h.changed_at,
                    reason=h.reason,
                    comment=h.comment,
                    is_reopen=h.is_reopen,
                )
                for h in history_map.get(app_item.id, [])
            ]
            timeline_items.append(
                CandidateApplicationHistoryItem(
                    application_id=app_item.id,
                    reference_number=app_item.reference_number,
                    job_id=app_item.job_id,
                    job_code=job_code,
                    job_title=job_title,
                    status=app_item.status.value,
                    source=app_item.source.value,
                    applied_at=app_item.applied_at,
                    last_status_changed_at=app_item.last_status_changed_at,
                    status_history=transitions,
                )
            )

        return CandidateHistoryResponse(
            candidate=candidate,
            applications=timeline_items,
        )
