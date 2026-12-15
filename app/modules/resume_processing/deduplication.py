"""Candidate deduplication, safe M3 profile reconciliation, and evidence-based job association."""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, ResourceNotFoundError
from app.modules.applications.schemas import ApplicationCreate, ApplicationRead
from app.modules.applications.service import ApplicationService
from app.modules.authorization.service import PrincipalContext
from app.modules.candidates.filters import CandidateFilterParams
from app.modules.candidates.models import CandidateSource
from app.modules.candidates.schemas import (
    CandidateCreate,
    CandidateRead,
    CandidateUpdate,
    normalize_candidate_email,
    normalize_phone_number,
)
from app.modules.candidates.service import CandidateService
from app.modules.jobs.filters import JobFilterParams
from app.modules.jobs.models import JobStatus
from app.modules.jobs.service import JobService
from app.modules.resume_processing.models import (
    CandidateProfileChangeHistory,
    ChangeHistorySource,
    ResumeDocument,
    ReviewTaskPriority,
    ReviewTaskType,
)
from app.modules.resume_processing.schemas import ParsedResumePayload


def _name_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.strip().lower(), b.strip().lower()).ratio()


@dataclass(frozen=True, slots=True)
class CandidateDeduplicationDecision:
    """Outcome of multi-signal candidate deduplication within an organization."""

    outcome: str
    matched_candidate: CandidateRead | None = None
    conflict_details: dict[str, object] = field(default_factory=dict)
    reason: str = ""


@dataclass(frozen=True, slots=True)
class ReconciliationResult:
    """Outcome of reconciling parsed resume info into M3 Candidate and Application records."""

    candidate: CandidateRead | None = None
    application: ApplicationRead | None = None
    requires_duplicate_review: bool = False
    requires_manual_review: bool = False
    review_tasks: list[
        tuple[ReviewTaskType, ReviewTaskPriority, str, str, dict[str, object], UUID | None]
    ] = field(default_factory=list)


class CandidateReconciler:
    """Integrates parsed resumes with M3 CandidateService, JobService, and ApplicationService."""

    def __init__(
        self,
        *,
        candidate_service: CandidateService,
        job_service: JobService,
        application_service: ApplicationService,
    ) -> None:
        self._candidates = candidate_service
        self._jobs = job_service
        self._applications = application_service

    async def check_candidate_duplicates(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        parsed: ParsedResumePayload,
    ) -> CandidateDeduplicationDecision:
        email = parsed.identity.email
        phone = parsed.identity.phone_number
        parsed_full = (parsed.identity.full_name or "").strip()

        if email:
            dup = await self._candidates.find_potential_duplicates(
                session,
                organization_id=organization_id,
                email=email,
                phone_number=phone,
            )
            if dup.email_matches:
                existing = dup.email_matches[0]
                existing_full = f"{existing.first_name} {existing.last_name}".strip()
                if parsed_full and _name_similarity(parsed_full, existing_full) < 0.45:
                    return CandidateDeduplicationDecision(
                        outcome="ambiguous_conflict",
                        matched_candidate=existing,
                        conflict_details={
                            "reason": "email_matches_different_name",
                            "existing_candidate_id": str(existing.id),
                            "existing_name": existing_full,
                            "parsed_name": parsed_full,
                            "email": email,
                        },
                        reason=(
                            f"Resume email '{email}' matches candidate '{existing_full}' "
                            f"but parsed name is '{parsed_full}'."
                        ),
                    )
                return CandidateDeduplicationDecision(
                    outcome="exact_email_match",
                    matched_candidate=existing,
                    reason="Matched active organization candidate by normalized email.",
                )

            if dup.phone_matches:
                phone_match = dup.phone_matches[0]
                existing_full = f"{phone_match.first_name} {phone_match.last_name}".strip()
                return CandidateDeduplicationDecision(
                    outcome="ambiguous_conflict",
                    matched_candidate=phone_match,
                    conflict_details={
                        "reason": "phone_matches_different_email",
                        "existing_candidate_id": str(phone_match.id),
                        "existing_email": phone_match.email,
                        "existing_name": existing_full,
                        "parsed_email": email,
                        "parsed_name": parsed_full,
                    },
                    reason=(
                        f"Phone number matches existing candidate '{existing_full}' "
                        f"with a different email ({phone_match.email} vs {email})."
                    ),
                )
            return CandidateDeduplicationDecision(
                outcome="create_new",
                reason="No existing candidate matched email or phone in organization.",
            )

        # No email extracted -> check phone or name signals before failing safely to manual review
        if phone:
            try:
                dup = await self._candidates.find_potential_duplicates(
                    session, organization_id=organization_id, phone_number=phone
                )
                if dup.phone_matches:
                    return CandidateDeduplicationDecision(
                        outcome="ambiguous_conflict",
                        matched_candidate=dup.phone_matches[0],
                        conflict_details={
                            "reason": "missing_email_phone_match",
                            "existing_candidate_id": str(dup.phone_matches[0].id),
                            "parsed_name": parsed_full,
                        },
                        reason="Resume lacks email and phone matches an existing candidate.",
                    )
            except Exception as exc:
                _ = exc

        if parsed_full:
            by_name = await self._candidates.list_candidates(
                session,
                organization_id=organization_id,
                filters=CandidateFilterParams(search=parsed_full, limit=5),
            )
            if by_name.items:
                return CandidateDeduplicationDecision(
                    outcome="ambiguous_conflict",
                    matched_candidate=by_name.items[0],
                    conflict_details={
                        "reason": "missing_email_name_similarity",
                        "existing_candidate_id": str(by_name.items[0].id),
                        "parsed_name": parsed_full,
                    },
                    reason="Resume lacks email address and name resembles an existing candidate.",
                )

        return CandidateDeduplicationDecision(
            outcome="insufficient_identity",
            conflict_details={"reason": "missing_candidate_email", "parsed_name": parsed_full},
            reason="Resume lacks a valid email address required to create a candidate profile.",
        )

    async def reconcile_and_associate(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        document: ResumeDocument,
        parsed: ParsedResumePayload,
        source: CandidateSource,
    ) -> ReconciliationResult:
        """Create or enrich candidate preserving manual edits, and associate open jobs."""
        decision = await self.check_candidate_duplicates(
            session, organization_id=organization_id, parsed=parsed
        )
        review_tasks: list[
            tuple[ReviewTaskType, ReviewTaskPriority, str, str, dict[str, object], UUID | None]
        ] = []

        if decision.outcome == "insufficient_identity":
            review_tasks.append(
                (
                    ReviewTaskType.LOW_CONFIDENCE_EXTRACTION,
                    ReviewTaskPriority.HIGH,
                    "Candidate email could not be extracted",
                    decision.reason,
                    decision.conflict_details,
                    document.target_job_id,
                )
            )
            return ReconciliationResult(requires_manual_review=True, review_tasks=review_tasks)

        if decision.outcome == "ambiguous_conflict":
            review_tasks.append(
                (
                    ReviewTaskType.DUPLICATE_CONFLICT,
                    ReviewTaskPriority.HIGH,
                    "Potential duplicate candidate requires recruiter review",
                    decision.reason,
                    decision.conflict_details,
                    document.target_job_id,
                )
            )
            return ReconciliationResult(
                candidate=decision.matched_candidate,
                requires_duplicate_review=True,
                review_tasks=review_tasks,
            )

        candidate_read: CandidateRead
        if decision.outcome == "create_new":
            first_name, last_name = self._split_name(parsed)
            linkedin_url, github_url, portfolio_url = self._extract_links(parsed)
            safe_phone = self._safe_phone(parsed.identity.phone_number)
            create_payload = CandidateCreate(
                first_name=first_name,
                last_name=last_name,
                email=normalize_candidate_email(parsed.identity.email or ""),
                phone_number=safe_phone,
                current_location=parsed.identity.current_location,
                headline=parsed.identity.headline,
                current_title=parsed.identity.current_title,
                current_employer=parsed.identity.current_employer,
                total_experience_months=parsed.total_experience_months,
                highest_education=parsed.highest_education,
                primary_skills=parsed.skills.all_skills[:15],
                secondary_skills=parsed.skills.all_skills[15:40],
                certifications=parsed.certifications[:25],
                portfolio_url=portfolio_url,
                linkedin_url=linkedin_url,
                github_url=github_url,
                source=source,
            )
            candidate_read = await self._candidates.create_candidate(
                session,
                actor=actor,
                organization_id=organization_id,
                payload=create_payload,
            )
            session.add(
                CandidateProfileChangeHistory(
                    organization_id=organization_id,
                    candidate_id=candidate_read.id,
                    resume_document_id=document.id,
                    changed_by_user_id=actor.user_id,
                    change_source=ChangeHistorySource.RESUME_INGESTION.value,
                    field_name="profile",
                    previous_value=None,
                    new_value=f"Created candidate {candidate_read.email}",
                    was_preserved_manual_edit=False,
                    reason="Candidate profile created from parsed resume",
                )
            )
        elif decision.matched_candidate is not None:
            candidate_read = await self._reconcile_existing_candidate(
                session,
                actor=actor,
                organization_id=organization_id,
                document=document,
                existing=decision.matched_candidate,
                parsed=parsed,
            )
        else:
            raise RuntimeError("Invalid deduplication state without matched candidate.")

        document.candidate_id = candidate_read.id

        # Evidence-based Job Association
        resolved_job_id, job_status, job_reason = await self._resolve_job_evidence(
            session,
            organization_id=organization_id,
            explicit_job_id=document.target_job_id,
            job_codes=parsed.job_code_references,
        )

        application_read: ApplicationRead | None = None
        if resolved_job_id is None:
            review_tasks.append(
                (
                    ReviewTaskType.MISSING_JOB_ASSOCIATION,
                    ReviewTaskPriority.MEDIUM,
                    "No open job association evidence found for resume",
                    job_reason,
                    {
                        "candidate_id": str(candidate_read.id),
                        "detected_job_codes": parsed.job_code_references,
                    },
                    None,
                )
            )
        elif job_status != JobStatus.OPEN.value:
            review_tasks.append(
                (
                    ReviewTaskType.MISSING_JOB_ASSOCIATION,
                    ReviewTaskPriority.MEDIUM,
                    f"Referenced job is not open (status: {job_status})",
                    job_reason,
                    {
                        "candidate_id": str(candidate_read.id),
                        "suggested_job_id": str(resolved_job_id),
                        "job_status": job_status,
                    },
                    resolved_job_id,
                )
            )
        else:
            document.target_job_id = resolved_job_id
            try:
                application_read = await self._applications.create_application(
                    session,
                    actor=actor,
                    organization_id=organization_id,
                    payload=ApplicationCreate(
                        job_id=resolved_job_id,
                        candidate_id=candidate_read.id,
                        source=source,
                        internal_remarks="Created from M4 resume ingestion pipeline",
                    ),
                )
                document.application_id = application_read.id
            except ConflictError:
                # Active application already exists for this candidate & job; continue cleanly
                pass

        return ReconciliationResult(
            candidate=candidate_read,
            application=application_read,
            requires_manual_review=bool(review_tasks),
            review_tasks=review_tasks,
        )

    async def _reconcile_existing_candidate(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        document: ResumeDocument,
        existing: CandidateRead,
        parsed: ParsedResumePayload,
    ) -> CandidateRead:
        """Enrich empty fields & merge new skills while preserving existing non-empty fields."""
        update_fields: dict[str, object] = {}
        linkedin_url, github_url, portfolio_url = self._extract_links(parsed)
        safe_phone = self._safe_phone(parsed.identity.phone_number)

        candidate_scalar_candidates: dict[str, object] = {
            "phone_number": safe_phone,
            "current_location": parsed.identity.current_location,
            "headline": parsed.identity.headline,
            "current_title": parsed.identity.current_title,
            "current_employer": parsed.identity.current_employer,
            "total_experience_months": parsed.total_experience_months,
            "highest_education": parsed.highest_education,
            "linkedin_url": linkedin_url,
            "github_url": github_url,
            "portfolio_url": portfolio_url,
        }

        for field_name, new_val in candidate_scalar_candidates.items():
            if new_val is None:
                continue
            current_val = getattr(existing, field_name)
            if current_val is None or (isinstance(current_val, str) and not current_val.strip()):
                update_fields[field_name] = new_val
                session.add(
                    CandidateProfileChangeHistory(
                        organization_id=organization_id,
                        candidate_id=existing.id,
                        resume_document_id=document.id,
                        changed_by_user_id=actor.user_id,
                        change_source=ChangeHistorySource.RESUME_INGESTION.value,
                        field_name=field_name,
                        previous_value=None,
                        new_value=str(new_val),
                        was_preserved_manual_edit=False,
                        reason="Filled previously missing field from newer resume",
                    )
                )
            elif str(current_val) != str(new_val):
                # Preserve existing verified/manual value without silently overwriting!
                session.add(
                    CandidateProfileChangeHistory(
                        organization_id=organization_id,
                        candidate_id=existing.id,
                        resume_document_id=document.id,
                        changed_by_user_id=actor.user_id,
                        change_source=ChangeHistorySource.RESUME_INGESTION.value,
                        field_name=field_name,
                        previous_value=str(current_val),
                        new_value=str(new_val),
                        was_preserved_manual_edit=True,
                        reason="Preserved existing candidate field instead of overwriting",
                    )
                )

        # Merge additive skills & certifications without discarding existing ones
        existing_primary_lower = {s.lower() for s in existing.primary_skills}
        added_skills = [
            s for s in parsed.skills.all_skills if s.lower() not in existing_primary_lower
        ]
        if added_skills:
            merged_secondary = list(
                dict.fromkeys([*existing.secondary_skills, *added_skills])
            )[:100]
            if merged_secondary != existing.secondary_skills:
                update_fields["secondary_skills"] = merged_secondary
                session.add(
                    CandidateProfileChangeHistory(
                        organization_id=organization_id,
                        candidate_id=existing.id,
                        resume_document_id=document.id,
                        changed_by_user_id=actor.user_id,
                        change_source=ChangeHistorySource.RESUME_INGESTION.value,
                        field_name="secondary_skills",
                        previous_value=", ".join(existing.secondary_skills),
                        new_value=", ".join(merged_secondary),
                        was_preserved_manual_edit=False,
                        reason="Merged newly extracted skills into secondary_skills",
                    )
                )

        if parsed.certifications:
            merged_certs = list(
                dict.fromkeys([*existing.certifications, *parsed.certifications])
            )[:100]
            if merged_certs != existing.certifications:
                update_fields["certifications"] = merged_certs

        if not update_fields:
            return existing
        return await self._candidates.update_candidate(
            session,
            actor=actor,
            organization_id=organization_id,
            candidate_id=existing.id,
            payload=CandidateUpdate(**update_fields),
        )

    async def _resolve_job_evidence(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        explicit_job_id: UUID | None,
        job_codes: list[str],
    ) -> tuple[UUID | None, str | None, str]:
        if explicit_job_id is not None:
            try:
                job = await self._jobs.get_job_entity_in_org(
                    session, organization_id=organization_id, job_id=explicit_job_id
                )
                return job.id, job.status, f"Explicit target job '{job.job_code}'."
            except ResourceNotFoundError:
                return (
                    None,
                    None,
                    "Explicit target job no longer exists or is outside organization scope.",
                )

        for code in job_codes:
            jobs_page = await self._jobs.list_jobs(
                session,
                organization_id=organization_id,
                filters=JobFilterParams(search=code, include_archived=True, limit=10),
            )
            for job_item in jobs_page.items:
                if job_item.job_code.lower() == code.lower():
                    return (
                        job_item.id,
                        job_item.status.value,
                        f"Matched explicit job code '{job_item.job_code}' in intake text.",
                    )

        return (
            None,
            None,
            "No target job ID or matching organization job code was found in email or resume.",
        )

    @staticmethod
    def _split_name(parsed: ParsedResumePayload) -> tuple[str, str]:
        first = (parsed.identity.first_name or "").strip()
        last = (parsed.identity.last_name or "").strip()
        if first and last:
            return first[:100], last[:100]
        full = (parsed.identity.full_name or "").strip()
        if full:
            parts = full.split()
            if len(parts) >= 2:
                return parts[0][:100], " ".join(parts[1:])[:100]
            return parts[0][:100], "Candidate"
        email_local = (parsed.identity.email or "candidate").split("@", 1)[0]
        return (email_local[:100] or "Unknown"), "Candidate"

    @staticmethod
    def _extract_links(parsed: ParsedResumePayload) -> tuple[str | None, str | None, str | None]:
        linkedin: str | None = None
        github: str | None = None
        portfolio: str | None = None
        for link in parsed.links:
            if link.kind == "linkedin" and linkedin is None:
                linkedin = link.url
            elif link.kind == "github" and github is None:
                github = link.url
            elif portfolio is None:
                portfolio = link.url
        return linkedin, github, portfolio

    @staticmethod
    def _safe_phone(raw_phone: str | None) -> str | None:
        if not raw_phone:
            return None
        try:
            display, _ = normalize_phone_number(raw_phone)
            return display
        except ValueError:
            return None
