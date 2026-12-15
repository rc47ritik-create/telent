"""Authoritative M2 role and permission definitions and matrix."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from app.modules.authorization.models import RoleScope


class SystemRole(StrEnum):
    """Built-in platform and organization roles."""

    PLATFORM_ADMIN = "platform_admin"
    ORGANIZATION_ADMIN = "organization_admin"
    RECRUITER = "recruiter"
    HR_MANAGER = "hr_manager"
    CANDIDATE = "candidate"


@dataclass(frozen=True, slots=True)
class PermissionSpec:
    """Metadata for a seeded permission."""

    key: str
    resource: str
    action: str
    description: str


@dataclass(frozen=True, slots=True)
class RoleSpec:
    """Metadata for a seeded system role."""

    name: SystemRole
    scope: RoleScope
    description: str


SYSTEM_ROLES: tuple[RoleSpec, ...] = (
    RoleSpec(
        name=SystemRole.PLATFORM_ADMIN,
        scope=RoleScope.PLATFORM,
        description="Platform-level administration across organizations and global configuration.",
    ),
    RoleSpec(
        name=SystemRole.ORGANIZATION_ADMIN,
        scope=RoleScope.ORGANIZATION,
        description=(
            "Manages users, memberships, roles, and workflows within a single organization."
        ),
    ),
    RoleSpec(
        name=SystemRole.RECRUITER,
        scope=RoleScope.ORGANIZATION,
        description=(
            "Executes recruitment, candidate, and interview scheduling workflows "
            "in an organization."
        ),
    ),
    RoleSpec(
        name=SystemRole.HR_MANAGER,
        scope=RoleScope.ORGANIZATION,
        description="Reviews candidates, interviews, and hiring reports within an organization.",
    ),
    RoleSpec(
        name=SystemRole.CANDIDATE,
        scope=RoleScope.PLATFORM,
        description=(
            "Self-service access restricted to own profile, applications, and interview sessions."
        ),
    ),
)

PERMISSION_DEFINITIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "organization.read",
        "organization",
        "read",
        "Read organization profile and settings.",
    ),
    PermissionSpec(
        "organization.update",
        "organization",
        "update",
        "Update organization profile and settings.",
    ),
    PermissionSpec(
        "users.read",
        "users",
        "read",
        "View user profiles and memberships within scope.",
    ),
    PermissionSpec(
        "users.invite",
        "users",
        "invite",
        "Invite or provision organization members.",
    ),
    PermissionSpec(
        "users.update",
        "users",
        "update",
        "Update organization member status or attributes.",
    ),
    PermissionSpec(
        "users.disable",
        "users",
        "disable",
        "Suspend or revoke organization member access.",
    ),
    PermissionSpec(
        "roles.read",
        "roles",
        "read",
        "View role definitions and assignments.",
    ),
    PermissionSpec(
        "roles.assign",
        "roles",
        "assign",
        "Assign or revoke organization-scoped roles.",
    ),
    PermissionSpec(
        "jobs.read",
        "jobs",
        "read",
        "Read job requisitions within authorized organization.",
    ),
    PermissionSpec(
        "jobs.create",
        "jobs",
        "create",
        "Create job requisitions within authorized organization.",
    ),
    PermissionSpec(
        "jobs.update",
        "jobs",
        "update",
        "Update job requisitions within authorized organization.",
    ),
    PermissionSpec(
        "jobs.publish",
        "jobs",
        "publish",
        "Publish or reopen job requisitions within authorized organization.",
    ),
    PermissionSpec(
        "jobs.pause",
        "jobs",
        "pause",
        "Pause open job requisitions within authorized organization.",
    ),
    PermissionSpec(
        "jobs.close",
        "jobs",
        "close",
        "Close job requisitions within authorized organization.",
    ),
    PermissionSpec(
        "jobs.archive",
        "jobs",
        "archive",
        "Archive closed or draft job requisitions within authorized organization.",
    ),
    PermissionSpec(
        "jobs.manage_requirements",
        "jobs",
        "manage_requirements",
        "Create or replace structured requirements for job requisitions.",
    ),
    PermissionSpec(
        "jobs.view_statistics",
        "jobs",
        "view_statistics",
        "View application pipeline statistics for jobs and organization.",
    ),
    PermissionSpec(
        "candidates.read",
        "candidates",
        "read",
        "Read candidate records within authorized organization.",
    ),
    PermissionSpec(
        "candidates.create",
        "candidates",
        "create",
        "Create candidate records within authorized organization.",
    ),
    PermissionSpec(
        "candidates.update",
        "candidates",
        "update",
        "Update candidate records within authorized organization.",
    ),
    PermissionSpec(
        "candidates.delete",
        "candidates",
        "delete",
        "Soft-delete or anonymize candidate profiles within authorized organization.",
    ),
    PermissionSpec(
        "candidates.view_history",
        "candidates",
        "view_history",
        "View candidate profile and application timeline history.",
    ),
    PermissionSpec(
        "candidates.manage_notes",
        "candidates",
        "manage_notes",
        "Create, edit, or delete internal recruitment notes on candidate profiles.",
    ),
    PermissionSpec(
        "applications.create",
        "applications",
        "create",
        "Create job applications linking candidates to open jobs.",
    ),
    PermissionSpec(
        "applications.read",
        "applications",
        "read",
        "View job applications within authorized organization.",
    ),
    PermissionSpec(
        "applications.update",
        "applications",
        "update",
        "Update application remarks or source metadata.",
    ),
    PermissionSpec(
        "applications.change_status",
        "applications",
        "change_status",
        "Transition job application workflow statuses.",
    ),
    PermissionSpec(
        "applications.assign_recruiter",
        "applications",
        "assign_recruiter",
        "Assign an authorized recruiter to an application.",
    ),
    PermissionSpec(
        "applications.assign_hr",
        "applications",
        "assign_hr",
        "Assign an authorized HR manager to an application.",
    ),
    PermissionSpec(
        "applications.view_history",
        "applications",
        "view_history",
        "View immutable application status transition history.",
    ),
    PermissionSpec(
        "applications.manage_notes",
        "applications",
        "manage_notes",
        "Create, edit, or delete internal recruitment notes on applications.",
    ),
    PermissionSpec(
        "interviews.read",
        "interviews",
        "read",
        "Read interview schedules and evaluations in scope.",
    ),
    PermissionSpec(
        "interviews.schedule",
        "interviews",
        "schedule",
        "Schedule or manage interviews in scope.",
    ),
    PermissionSpec(
        "reports.read",
        "reports",
        "read",
        "View recruitment and interview reports in scope.",
    ),
    PermissionSpec(
        "reports.export",
        "reports",
        "export",
        "Export recruitment and evaluation reports in scope.",
    ),
    PermissionSpec(
        "audit.read",
        "audit",
        "read",
        "Read security and authorization audit logs in scope.",
    ),
    PermissionSpec(
        "email_accounts.read",
        "email_accounts",
        "read",
        "View connected recruitment email accounts and sync status in scope.",
    ),
    PermissionSpec(
        "email_accounts.connect",
        "email_accounts",
        "connect",
        "Initiate and complete OAuth connection for recruitment email accounts.",
    ),
    PermissionSpec(
        "email_accounts.update",
        "email_accounts",
        "update",
        "Update email account filter rules and sync settings.",
    ),
    PermissionSpec(
        "email_accounts.disconnect",
        "email_accounts",
        "disconnect",
        "Disconnect recruitment email accounts and revoke stored credentials.",
    ),
    PermissionSpec(
        "email_accounts.sync",
        "email_accounts",
        "sync",
        "Trigger manual synchronization of connected recruitment email accounts.",
    ),
    PermissionSpec(
        "email_ingestion.read",
        "email_ingestion",
        "read",
        "View ingested email logs, attachments, and sync history in scope.",
    ),
    PermissionSpec(
        "email_ingestion.reprocess",
        "email_ingestion",
        "reprocess",
        "Reprocess failed or skipped ingested emails and attachments.",
    ),
    PermissionSpec(
        "resumes.upload",
        "resumes",
        "upload",
        "Upload candidate resumes manually within authorized organization.",
    ),
    PermissionSpec(
        "resumes.read",
        "resumes",
        "read",
        "View resume documents, processing statuses, and structured extractions.",
    ),
    PermissionSpec(
        "resumes.download",
        "resumes",
        "download",
        "Download original stored resume files via authorized endpoints.",
    ),
    PermissionSpec(
        "resumes.reprocess",
        "resumes",
        "reprocess",
        "Re-enqueue resume documents for extraction, OCR, or parsing.",
    ),
    PermissionSpec(
        "resumes.delete",
        "resumes",
        "delete",
        "Soft-delete stored resume documents within authorized organization.",
    ),
    PermissionSpec(
        "resume_reviews.read",
        "resume_reviews",
        "read",
        "View resume review tasks, conflicts, and extraction review queues.",
    ),
    PermissionSpec(
        "resume_reviews.approve",
        "resume_reviews",
        "approve",
        "Approve extracted candidate data or duplicate resolution tasks.",
    ),
    PermissionSpec(
        "resume_reviews.edit",
        "resume_reviews",
        "edit",
        "Submit manual corrections to extracted resume fields and candidate mappings.",
    ),
    PermissionSpec(
        "resume_reviews.reject",
        "resume_reviews",
        "reject",
        "Reject invalid or non-applicable resume review tasks.",
    ),
)

ALL_PERMISSION_KEYS: frozenset[str] = frozenset(p.key for p in PERMISSION_DEFINITIONS)

ROLE_PERMISSION_MATRIX: dict[SystemRole, frozenset[str]] = {
    SystemRole.PLATFORM_ADMIN: ALL_PERMISSION_KEYS,
    SystemRole.ORGANIZATION_ADMIN: ALL_PERMISSION_KEYS,
    SystemRole.RECRUITER: frozenset(
        {
            "organization.read",
            "users.read",
            "jobs.read",
            "jobs.create",
            "jobs.update",
            "jobs.publish",
            "jobs.pause",
            "jobs.close",
            "jobs.manage_requirements",
            "jobs.view_statistics",
            "candidates.read",
            "candidates.create",
            "candidates.update",
            "candidates.view_history",
            "candidates.manage_notes",
            "applications.create",
            "applications.read",
            "applications.update",
            "applications.change_status",
            "applications.assign_recruiter",
            "applications.assign_hr",
            "applications.view_history",
            "applications.manage_notes",
            "interviews.read",
            "interviews.schedule",
            "reports.read",
            "email_accounts.read",
            "email_accounts.connect",
            "email_accounts.update",
            "email_accounts.disconnect",
            "email_accounts.sync",
            "email_ingestion.read",
            "email_ingestion.reprocess",
            "resumes.upload",
            "resumes.read",
            "resumes.download",
            "resumes.reprocess",
            "resume_reviews.read",
            "resume_reviews.approve",
            "resume_reviews.edit",
            "resume_reviews.reject",
        }
    ),
    SystemRole.HR_MANAGER: frozenset(
        {
            "organization.read",
            "users.read",
            "jobs.read",
            "jobs.view_statistics",
            "candidates.read",
            "candidates.view_history",
            "candidates.manage_notes",
            "applications.read",
            "applications.change_status",
            "applications.assign_hr",
            "applications.view_history",
            "applications.manage_notes",
            "interviews.read",
            "reports.read",
            "reports.export",
            "email_accounts.read",
            "email_ingestion.read",
            "resumes.read",
            "resumes.download",
            "resume_reviews.read",
            "resume_reviews.approve",
            "resume_reviews.edit",
            "resume_reviews.reject",
        }
    ),
    # Candidate operates on self-owned resources; no internal recruiter/HR permissions.
    SystemRole.CANDIDATE: frozenset(),
}
