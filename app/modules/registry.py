"""Documented module boundaries and import rules for the modular monolith.

Architectural Import Rules:
1. `app.common` and `app.core` may be imported by any layer, but MUST NOT import from
   `app.api`, `app.services`, `app.modules`, or `app.workers`.
2. `app.database` and `app.integrations` may import from `app.core` and `app.common`.
3. Future domain modules under `app.modules.<domain>` own their own models, schemas,
   repositories, and domain services. They MUST NOT import from `app.api` and MUST NOT
   reach directly into another domain module's ORM models or private repositories.
4. Cross-module coordination happens through explicit service interfaces or worker task
   envelopes (`app.workers.contracts`).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DomainModuleDescriptor:
    """Metadata describing a planned domain module and its milestone target."""

    name: str
    milestone: str
    responsibility: str
    tenant_scoped: bool = True


PLANNED_MODULES: tuple[DomainModuleDescriptor, ...] = (
    DomainModuleDescriptor(
        name="identity",
        milestone="M2",
        responsibility="Custom JWT authentication, session lifecycle, and RBAC policies.",
        tenant_scoped=True,
    ),
    DomainModuleDescriptor(
        name="organizations",
        milestone="M2",
        responsibility="Organization tenants, recruiter/HR teams, and access boundaries.",
        tenant_scoped=False,
    ),
    DomainModuleDescriptor(
        name="jobs",
        milestone="M3",
        responsibility="Job requisitions, status transitions, and structured role requirements.",
    ),
    DomainModuleDescriptor(
        name="candidates",
        milestone="M3",
        responsibility="Talent-pool candidate profiles, duplicate detection, and anonymization.",
    ),
    DomainModuleDescriptor(
        name="applications",
        milestone="M3",
        responsibility="Job applications, status workflow history, and team assignments.",
    ),
    DomainModuleDescriptor(
        name="notes",
        milestone="M3",
        responsibility="Private internal recruitment notes on candidates and applications.",
    ),
    DomainModuleDescriptor(
        name="email_ingestion",
        milestone="M4",
        responsibility=(
            "Connected Gmail/Microsoft recruitment inboxes, OAuth credentials, and email sync."
        ),
    ),
    DomainModuleDescriptor(
        name="resume_processing",
        milestone="M4",
        responsibility=(
            "Secure resume upload, validation, extraction/OCR, structured parsing, and review."
        ),
    ),
    DomainModuleDescriptor(
        name="knowledge_base",
        milestone="M5",
        responsibility="Role-specific knowledge bases, chunking, and pgvector RAG indices.",
    ),
    DomainModuleDescriptor(
        name="matching",
        milestone="M7",
        responsibility="Semantic candidate-to-job matching and scoring pipelines.",
    ),
    DomainModuleDescriptor(
        name="interviews",
        milestone="M8-M10",
        responsibility=(
            "Adaptive AI interview orchestration, voice/avatar sessions, and integrity events."
        ),
    ),
    DomainModuleDescriptor(
        name="evaluation",
        milestone="M8-M10",
        responsibility="Structured interview evaluation, scoring rubrics, and hiring reports.",
    ),
)
