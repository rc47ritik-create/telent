"""Alembic asynchronous migration environment."""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from app.core.config import get_settings
from app.database.base import Base
from app.modules.applications import models as _application_models  # noqa: F401
from app.modules.audit import models as _audit_models  # noqa: F401
from app.modules.authentication import models as _auth_models  # noqa: F401
from app.modules.authorization import models as _authz_models  # noqa: F401
from app.modules.candidates import models as _candidate_models  # noqa: F401
from app.modules.email_ingestion import models as _email_ingestion_models  # noqa: F401
from app.modules.identity import models as _identity_models  # noqa: F401
from app.modules.jobs import models as _job_models  # noqa: F401
from app.modules.notes import models as _note_models  # noqa: F401
from app.modules.organizations import models as _org_models  # noqa: F401
from app.modules.resume_processing import models as _resume_models  # noqa: F401
from app.modules.sessions import models as _session_models  # noqa: F401
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _resolve_database_url() -> str:
    configured = config.get_main_option("sqlalchemy.url")
    if configured:
        return configured
    return get_settings().sqlalchemy_database_url


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode without opening a database connection."""
    url = _resolve_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Execute migrations against a synchronous connection wrapper."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Create async engine and execute migrations."""
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = _resolve_database_url()

    connectable = async_engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode using asyncio."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
