"""Secure CLI bootstrap for initial platform_admin provisioning (never via public /register)."""

from __future__ import annotations

import argparse
import asyncio
import os
from datetime import UTC, datetime

from app.core.config import Settings, load_settings
from app.core.logging import configure_logging
from app.database.session import DatabaseManager
from app.modules.audit.service import AuditService
from app.modules.authentication.passwords import PasswordService
from app.modules.authorization.constants import SystemRole
from app.modules.authorization.repository import AuthorizationRepository
from app.modules.identity.models import UserStatus
from app.modules.identity.repository import IdentityRepository, normalize_email


async def bootstrap_platform_admin(
    *,
    email: str,
    password: str,
    first_name: str,
    last_name: str,
    settings: Settings | None = None,
) -> None:
    """Create or elevate the initial platform_admin account idempotently."""
    cfg = settings or load_settings()
    configure_logging(cfg)

    db = DatabaseManager(cfg)
    await db.startup()
    try:
        passwords = PasswordService(cfg)
        identity_repo = IdentityRepository()
        authz_repo = AuthorizationRepository()
        audit_service = AuditService()

        norm_email = normalize_email(email)
        pw_hash = passwords.hash_password(password)

        async with db.transaction() as session:
            role = await authz_repo.get_system_role_by_name(
                session, SystemRole.PLATFORM_ADMIN.value
            )
            if role is None:
                raise RuntimeError(
                    "Seeded 'platform_admin' role not found. Run alembic upgrade head."
                )

            user = await identity_repo.get_by_email(session, norm_email)
            if user is None:
                user = await identity_repo.create(
                    session,
                    email=norm_email,
                    password_hash=pw_hash,
                    first_name=first_name,
                    last_name=last_name,
                    phone_number=None,
                    status=UserStatus.ACTIVE.value,
                )
                user.email_verified_at = datetime.now(tz=UTC)
                await session.flush()

            existing = await authz_repo.find_existing_assignment(
                session,
                user_id=user.id,
                role_id=role.id,
                organization_id=None,
            )
            if existing is None:
                await authz_repo.create_assignment(
                    session,
                    user_id=user.id,
                    role_id=role.id,
                    organization_id=None,
                    assigned_by=None,
                )

            await audit_service.record_event(
                session,
                event_type="auth.platform_admin_bootstrapped",
                resource_type="user",
                resource_id=user.id,
                actor_user_id=user.id,
                metadata={"role": SystemRole.PLATFORM_ADMIN.value},
            )
        print(f"Platform admin ready: {norm_email}")
    finally:
        await db.shutdown()


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Bootstrap initial platform_admin user.")
    parser.add_argument("--email", default=os.environ.get("BOOTSTRAP_ADMIN_EMAIL"))
    parser.add_argument("--password", default=os.environ.get("BOOTSTRAP_ADMIN_PASSWORD"))
    parser.add_argument(
        "--first-name",
        default=os.environ.get("BOOTSTRAP_ADMIN_FIRST_NAME", "Platform"),
    )
    parser.add_argument(
        "--last-name",
        default=os.environ.get("BOOTSTRAP_ADMIN_LAST_NAME", "Admin"),
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    if not args.email or not args.password:
        raise SystemExit(
            "Both --email / BOOTSTRAP_ADMIN_EMAIL and "
            "--password / BOOTSTRAP_ADMIN_PASSWORD are required."
        )
    asyncio.run(
        bootstrap_platform_admin(
            email=args.email,
            password=args.password,
            first_name=args.first_name,
            last_name=args.last_name,
        )
    )
