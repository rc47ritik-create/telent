"""Create M2 identity, organization, RBAC, session, token, and audit schema.

Revision ID: 20261215_0002
Revises: 20261215_0001
Create Date: 2026-12-15 09:40:00+00:00
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261215_0002"
down_revision: str | Sequence[str] | None = "20261215_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SYSTEM_ROLES: tuple[tuple[str, str, str], ...] = (
    (
        "platform_admin",
        "platform",
        "Platform-level administration across organizations and global configuration.",
    ),
    (
        "organization_admin",
        "organization",
        "Manages users, memberships, roles, and workflows within a single organization.",
    ),
    (
        "recruiter",
        "organization",
        "Executes recruitment, candidate, and interview scheduling workflows in an organization.",
    ),
    (
        "hr_manager",
        "organization",
        "Reviews candidates, interviews, and hiring reports within an organization.",
    ),
    (
        "candidate",
        "platform",
        "Self-service access restricted to own profile, applications, and interview sessions.",
    ),
)

_PERMISSIONS: tuple[tuple[str, str, str, str], ...] = (
    ("organization.read", "organization", "read", "Read organization profile and settings."),
    ("organization.update", "organization", "update", "Update organization profile and settings."),
    ("users.read", "users", "read", "View user profiles and memberships within scope."),
    ("users.invite", "users", "invite", "Invite or provision organization members."),
    ("users.update", "users", "update", "Update organization member status or attributes."),
    ("users.disable", "users", "disable", "Suspend or revoke organization member access."),
    ("roles.read", "roles", "read", "View role definitions and assignments."),
    ("roles.assign", "roles", "assign", "Assign or revoke organization-scoped roles."),
    ("jobs.read", "jobs", "read", "Read job requisitions within authorized organization."),
    ("jobs.create", "jobs", "create", "Create job requisitions within authorized organization."),
    ("jobs.update", "jobs", "update", "Update job requisitions within authorized organization."),
    (
        "candidates.read",
        "candidates",
        "read",
        "Read candidate records within authorized organization.",
    ),
    (
        "candidates.create",
        "candidates",
        "create",
        "Create candidate records within authorized organization.",
    ),
    (
        "candidates.update",
        "candidates",
        "update",
        "Update candidate records within authorized organization.",
    ),
    ("interviews.read", "interviews", "read", "Read interview schedules and evaluations in scope."),
    ("interviews.schedule", "interviews", "schedule", "Schedule or manage interviews in scope."),
    ("reports.read", "reports", "read", "View recruitment and interview reports in scope."),
    ("reports.export", "reports", "export", "Export recruitment and evaluation reports in scope."),
    ("audit.read", "audit", "read", "Read security and authorization audit logs in scope."),
)

_ALL_PERM_KEYS: tuple[str, ...] = tuple(p[0] for p in _PERMISSIONS)

_ROLE_PERMS: dict[str, tuple[str, ...]] = {
    "platform_admin": _ALL_PERM_KEYS,
    "organization_admin": _ALL_PERM_KEYS,
    "recruiter": (
        "organization.read",
        "users.read",
        "jobs.read",
        "jobs.create",
        "jobs.update",
        "candidates.read",
        "candidates.create",
        "candidates.update",
        "interviews.read",
        "interviews.schedule",
        "reports.read",
    ),
    "hr_manager": (
        "organization.read",
        "users.read",
        "jobs.read",
        "candidates.read",
        "interviews.read",
        "reports.read",
        "reports.export",
    ),
    "candidate": (),
}


def upgrade() -> None:
    """Create M2 identity, RBAC, session, recovery token, and audit tables and seed defaults."""
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.String(length=512), nullable=False),
        sa.Column("first_name", sa.String(length=100), nullable=False),
        sa.Column("last_name", sa.String(length=100), nullable=False),
        sa.Column("phone_number", sa.String(length=32), nullable=True),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'pending_verification'"),
            nullable=False,
        ),
        sa.Column("token_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "failed_login_attempts", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending_verification', 'active', 'suspended', 'disabled')",
            name=op.f("ck_users_valid_user_status"),
        ),
        sa.CheckConstraint(
            "email = lower(btrim(email))",
            name=op.f("ck_users_email_normalized_lowercase"),
        ),
        sa.CheckConstraint(
            "failed_login_attempts >= 0",
            name=op.f("ck_users_non_negative_failed_attempts"),
        ),
        sa.CheckConstraint(
            "token_version >= 1",
            name=op.f("ck_users_positive_token_version"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
    )
    op.create_index(op.f("ix_users_status"), "users", ["status"], unique=False)
    op.create_index("uq_users_email_lower", "users", [sa.text("lower(email)")], unique=True)

    op.create_table(
        "organizations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('active', 'suspended', 'archived')",
            name=op.f("ck_organizations_valid_organization_status"),
        ),
        sa.CheckConstraint(
            "slug = lower(btrim(slug))",
            name=op.f("ck_organizations_slug_normalized_lowercase"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organizations")),
        sa.UniqueConstraint("slug", name=op.f("uq_organizations_slug")),
    )
    op.create_index(op.f("ix_organizations_status"), "organizations", ["status"], unique=False)

    op.create_table(
        "organization_memberships",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "membership_status",
            sa.String(length=32),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "membership_status IN ('invited', 'active', 'suspended', 'revoked')",
            name=op.f("ck_organization_memberships_valid_membership_status"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_organization_memberships_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_organization_memberships_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organization_memberships")),
        sa.UniqueConstraint("user_id", "organization_id", name="uq_org_membership_user_org"),
    )
    op.create_index(
        op.f("ix_organization_memberships_membership_status"),
        "organization_memberships",
        ["membership_status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_organization_memberships_organization_id"),
        "organization_memberships",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_organization_memberships_user_id"),
        "organization_memberships",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "roles",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("scope", sa.String(length=32), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("is_system_role", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "scope IN ('platform', 'organization')",
            name=op.f("ck_roles_valid_role_scope"),
        ),
        sa.CheckConstraint(
            "(is_system_role = true AND organization_id IS NULL) OR "
            "(is_system_role = false AND scope = 'organization' AND organization_id IS NOT NULL)",
            name=op.f("ck_roles_valid_system_vs_custom_role_scope"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_roles_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_roles")),
    )
    op.create_index(op.f("ix_roles_organization_id"), "roles", ["organization_id"], unique=False)
    op.create_index(op.f("ix_roles_scope"), "roles", ["scope"], unique=False)
    op.create_index(
        "uq_roles_system_name",
        "roles",
        ["name"],
        unique=True,
        postgresql_where=sa.text("organization_id IS NULL"),
    )
    op.create_index(
        "uq_roles_org_name",
        "roles",
        ["organization_id", "name"],
        unique=True,
        postgresql_where=sa.text("organization_id IS NOT NULL"),
    )

    op.create_table(
        "permissions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("permission_key", sa.String(length=100), nullable=False),
        sa.Column("resource", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_permissions")),
        sa.UniqueConstraint("permission_key", name=op.f("uq_permissions_permission_key")),
    )
    op.create_index(op.f("ix_permissions_resource"), "permissions", ["resource"], unique=False)

    op.create_table(
        "role_permissions",
        sa.Column("role_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("permission_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["permission_id"],
            ["permissions.id"],
            name=op.f("fk_role_permissions_permission_id_permissions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["roles.id"],
            name=op.f("fk_role_permissions_role_id_roles"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("role_id", "permission_id", name=op.f("pk_role_permissions")),
    )

    op.create_table(
        "user_role_assignments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("assigned_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["assigned_by"],
            ["users.id"],
            name=op.f("fk_user_role_assignments_assigned_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_user_role_assignments_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["role_id"],
            ["roles.id"],
            name=op.f("fk_user_role_assignments_role_id_roles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_role_assignments_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_role_assignments")),
    )
    op.create_index(
        op.f("ix_user_role_assignments_organization_id"),
        "user_role_assignments",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_user_role_assignments_role_id"),
        "user_role_assignments",
        ["role_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_user_role_assignments_user_id"),
        "user_role_assignments",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "uq_user_role_platform",
        "user_role_assignments",
        ["user_id", "role_id"],
        unique=True,
        postgresql_where=sa.text("organization_id IS NULL"),
    )
    op.create_index(
        "uq_user_role_org",
        "user_role_assignments",
        ["user_id", "role_id", "organization_id"],
        unique=True,
        postgresql_where=sa.text("organization_id IS NOT NULL"),
    )

    op.create_table(
        "auth_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False),
        sa.Column("family_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_reason", sa.String(length=64), nullable=True),
        sa.Column("replaced_by_token_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("ip_prefix", sa.String(length=64), nullable=True),
        sa.Column("user_agent_summary", sa.String(length=160), nullable=True),
        sa.ForeignKeyConstraint(
            ["replaced_by_token_id"],
            ["auth_sessions.id"],
            name=op.f("fk_auth_sessions_replaced_by_token_id_auth_sessions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_auth_sessions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auth_sessions")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_auth_sessions_token_hash")),
    )
    op.create_index(
        op.f("ix_auth_sessions_expires_at"), "auth_sessions", ["expires_at"], unique=False
    )
    op.create_index(
        op.f("ix_auth_sessions_family_id"), "auth_sessions", ["family_id"], unique=False
    )
    op.create_index(op.f("ix_auth_sessions_user_id"), "auth_sessions", ["user_id"], unique=False)

    op.create_table(
        "email_verification_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_email_verification_tokens_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_verification_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_email_verification_tokens_token_hash")),
    )
    op.create_index(
        op.f("ix_email_verification_tokens_expires_at"),
        "email_verification_tokens",
        ["expires_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_email_verification_tokens_user_id"),
        "email_verification_tokens",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "password_reset_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_password_reset_tokens_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_password_reset_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_password_reset_tokens_token_hash")),
    )
    op.create_index(
        op.f("ix_password_reset_tokens_expires_at"),
        "password_reset_tokens",
        ["expires_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_password_reset_tokens_user_id"),
        "password_reset_tokens",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column("resource_type", sa.String(length=64), nullable=False),
        sa.Column("resource_id", sa.String(length=128), nullable=True),
        sa.Column("request_id", sa.String(length=128), nullable=True),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_audit_logs_actor_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_audit_logs_organization_id_organizations"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_logs")),
    )
    op.create_index(
        op.f("ix_audit_logs_actor_user_id"), "audit_logs", ["actor_user_id"], unique=False
    )
    op.create_index(op.f("ix_audit_logs_created_at"), "audit_logs", ["created_at"], unique=False)
    op.create_index(op.f("ix_audit_logs_event_type"), "audit_logs", ["event_type"], unique=False)
    op.create_index(
        op.f("ix_audit_logs_organization_id"), "audit_logs", ["organization_id"], unique=False
    )
    op.create_index(op.f("ix_audit_logs_request_id"), "audit_logs", ["request_id"], unique=False)

    # Seed initial system roles, permissions, and role_permissions
    roles_table = sa.table(
        "roles",
        sa.column("id", postgresql.UUID(as_uuid=True)),
        sa.column("name", sa.String),
        sa.column("scope", sa.String),
        sa.column("description", sa.String),
        sa.column("is_system_role", sa.Boolean),
        sa.column("organization_id", postgresql.UUID(as_uuid=True)),
    )
    perms_table = sa.table(
        "permissions",
        sa.column("id", postgresql.UUID(as_uuid=True)),
        sa.column("permission_key", sa.String),
        sa.column("resource", sa.String),
        sa.column("action", sa.String),
        sa.column("description", sa.String),
    )
    role_perms_table = sa.table(
        "role_permissions",
        sa.column("role_id", postgresql.UUID(as_uuid=True)),
        sa.column("permission_id", postgresql.UUID(as_uuid=True)),
    )

    role_ids: dict[str, uuid.UUID] = {}
    role_rows = []
    for r_name, r_scope, r_desc in _SYSTEM_ROLES:
        rid = uuid.uuid4()
        role_ids[r_name] = rid
        role_rows.append(
            {
                "id": rid,
                "name": r_name,
                "scope": r_scope,
                "description": r_desc,
                "is_system_role": True,
                "organization_id": None,
            }
        )
    op.bulk_insert(roles_table, role_rows)

    perm_ids: dict[str, uuid.UUID] = {}
    perm_rows = []
    for p_key, p_res, p_act, p_desc in _PERMISSIONS:
        pid = uuid.uuid4()
        perm_ids[p_key] = pid
        perm_rows.append(
            {
                "id": pid,
                "permission_key": p_key,
                "resource": p_res,
                "action": p_act,
                "description": p_desc,
            }
        )
    op.bulk_insert(perms_table, perm_rows)

    rp_rows = []
    for role_name, perm_keys in _ROLE_PERMS.items():
        rid = role_ids[role_name]
        for p_key in perm_keys:
            rp_rows.append({"role_id": rid, "permission_id": perm_ids[p_key]})
    op.bulk_insert(role_perms_table, rp_rows)


def downgrade() -> None:
    """Drop M2 schema tables in reverse dependency order."""
    op.drop_table("audit_logs")
    op.drop_table("password_reset_tokens")
    op.drop_table("email_verification_tokens")
    op.drop_table("auth_sessions")
    op.drop_table("user_role_assignments")
    op.drop_table("role_permissions")
    op.drop_table("permissions")
    op.drop_table("roles")
    op.drop_table("organization_memberships")
    op.drop_table("organizations")
    op.drop_table("users")
