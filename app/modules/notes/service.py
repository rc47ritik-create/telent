"""Internal recruitment notes domain service with author/admin access enforcement."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination import PageMeta
from app.core.exceptions import AuthorizationError, ResourceNotFoundError
from app.modules.applications.service import ApplicationService
from app.modules.audit.service import AuditService
from app.modules.authorization.constants import SystemRole
from app.modules.authorization.service import PrincipalContext
from app.modules.candidates.service import CandidateService
from app.modules.notes.models import RecruitmentNote
from app.modules.notes.repository import NoteRepository
from app.modules.notes.schemas import (
    NoteCreate,
    NoteListResponse,
    NoteUpdate,
    RecruitmentNoteRead,
)


def _ensure_can_modify_note(
    *, actor: PrincipalContext, organization_id: UUID, note: RecruitmentNote
) -> None:
    if actor.is_platform_admin or actor.has_org_role(
        organization_id, SystemRole.ORGANIZATION_ADMIN.value
    ):
        return
    if note.author_user_id is not None and note.author_user_id == actor.user_id:
        return
    raise AuthorizationError(
        "Only the note author or an organization administrator can modify this note."
    )


class NoteService:
    """Business logic for private internal recruitment notes (never exposed to candidates)."""

    def __init__(
        self,
        *,
        note_repo: NoteRepository | None = None,
        candidate_service: CandidateService | None = None,
        application_service: ApplicationService | None = None,
        audit_service: AuditService | None = None,
    ) -> None:
        self._repo = note_repo or NoteRepository()
        self._candidate_service = candidate_service or CandidateService()
        self._application_service = application_service or ApplicationService()
        self._audit = audit_service or AuditService()

    async def create_candidate_note(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        candidate_id: UUID,
        payload: NoteCreate,
    ) -> RecruitmentNoteRead:
        await self._candidate_service.get_candidate_entity_in_org(
            session, organization_id=organization_id, candidate_id=candidate_id
        )
        note = RecruitmentNote(
            organization_id=organization_id,
            candidate_id=candidate_id,
            application_id=None,
            author_user_id=actor.user_id,
            content=payload.content,
        )
        await self._repo.create(session, note)
        await self._audit.record_event(
            session,
            event_type="note.created",
            resource_type="recruitment_note",
            resource_id=note.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"candidate_id": str(candidate_id)},
        )
        return RecruitmentNoteRead.model_validate(note)

    async def list_candidate_notes(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        candidate_id: UUID,
        limit: int = 50,
        offset: int = 0,
    ) -> NoteListResponse:
        await self._candidate_service.get_candidate_entity_in_org(
            session,
            organization_id=organization_id,
            candidate_id=candidate_id,
            include_deleted=True,
        )
        items, total = await self._repo.list_for_candidate(
            session,
            organization_id=organization_id,
            candidate_id=candidate_id,
            limit=limit,
            offset=offset,
        )
        reads = [RecruitmentNoteRead.model_validate(item) for item in items]
        return NoteListResponse(
            items=reads,
            meta=PageMeta(
                total=total,
                limit=limit,
                offset=offset,
                has_more=(offset + len(reads)) < total,
            ),
        )

    async def update_candidate_note(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        candidate_id: UUID,
        note_id: UUID,
        payload: NoteUpdate,
    ) -> RecruitmentNoteRead:
        note = await self._repo.get_by_id_for_candidate(
            session,
            organization_id=organization_id,
            candidate_id=candidate_id,
            note_id=note_id,
        )
        if note is None:
            raise ResourceNotFoundError("Recruitment note not found.")
        _ensure_can_modify_note(actor=actor, organization_id=organization_id, note=note)

        note.content = payload.content
        await session.flush()
        await session.refresh(note)
        await self._audit.record_event(
            session,
            event_type="note.updated",
            resource_type="recruitment_note",
            resource_id=note.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"candidate_id": str(candidate_id)},
        )
        return RecruitmentNoteRead.model_validate(note)

    async def delete_candidate_note(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        candidate_id: UUID,
        note_id: UUID,
    ) -> None:
        note = await self._repo.get_by_id_for_candidate(
            session,
            organization_id=organization_id,
            candidate_id=candidate_id,
            note_id=note_id,
        )
        if note is None:
            raise ResourceNotFoundError("Recruitment note not found.")
        _ensure_can_modify_note(actor=actor, organization_id=organization_id, note=note)

        note.deleted_at = datetime.now(tz=UTC)
        await session.flush()
        await self._audit.record_event(
            session,
            event_type="note.deleted",
            resource_type="recruitment_note",
            resource_id=note.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"candidate_id": str(candidate_id)},
        )

    async def create_application_note(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        application_id: UUID,
        payload: NoteCreate,
    ) -> RecruitmentNoteRead:
        app = await self._application_service.get_application_entity_in_org(
            session, organization_id=organization_id, application_id=application_id
        )
        note = RecruitmentNote(
            organization_id=organization_id,
            candidate_id=app.candidate_id,
            application_id=app.id,
            author_user_id=actor.user_id,
            content=payload.content,
        )
        await self._repo.create(session, note)
        await self._audit.record_event(
            session,
            event_type="note.created",
            resource_type="recruitment_note",
            resource_id=note.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={
                "application_id": str(app.id),
                "candidate_id": str(app.candidate_id),
            },
        )
        return RecruitmentNoteRead.model_validate(note)

    async def list_application_notes(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        application_id: UUID,
        limit: int = 50,
        offset: int = 0,
    ) -> NoteListResponse:
        await self._application_service.get_application_entity_in_org(
            session, organization_id=organization_id, application_id=application_id
        )
        items, total = await self._repo.list_for_application(
            session,
            organization_id=organization_id,
            application_id=application_id,
            limit=limit,
            offset=offset,
        )
        reads = [RecruitmentNoteRead.model_validate(item) for item in items]
        return NoteListResponse(
            items=reads,
            meta=PageMeta(
                total=total,
                limit=limit,
                offset=offset,
                has_more=(offset + len(reads)) < total,
            ),
        )

    async def update_application_note(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        application_id: UUID,
        note_id: UUID,
        payload: NoteUpdate,
    ) -> RecruitmentNoteRead:
        note = await self._repo.get_by_id_for_application(
            session,
            organization_id=organization_id,
            application_id=application_id,
            note_id=note_id,
        )
        if note is None:
            raise ResourceNotFoundError("Recruitment note not found.")
        _ensure_can_modify_note(actor=actor, organization_id=organization_id, note=note)

        note.content = payload.content
        await session.flush()
        await session.refresh(note)
        await self._audit.record_event(
            session,
            event_type="note.updated",
            resource_type="recruitment_note",
            resource_id=note.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"application_id": str(application_id)},
        )
        return RecruitmentNoteRead.model_validate(note)

    async def delete_application_note(
        self,
        session: AsyncSession,
        *,
        actor: PrincipalContext,
        organization_id: UUID,
        application_id: UUID,
        note_id: UUID,
    ) -> None:
        note = await self._repo.get_by_id_for_application(
            session,
            organization_id=organization_id,
            application_id=application_id,
            note_id=note_id,
        )
        if note is None:
            raise ResourceNotFoundError("Recruitment note not found.")
        _ensure_can_modify_note(actor=actor, organization_id=organization_id, note=note)

        note.deleted_at = datetime.now(tz=UTC)
        await session.flush()
        await self._audit.record_event(
            session,
            event_type="note.deleted",
            resource_type="recruitment_note",
            resource_id=note.id,
            actor_user_id=actor.user_id,
            organization_id=organization_id,
            metadata={"application_id": str(application_id)},
        )
