"""Integration tests against real PostgreSQL 16 + pgvector and Alembic migrations."""

from __future__ import annotations

import asyncio

import httpx
import pytest
from alembic import command
from alembic.config import Config
from app.core.config import Settings
from app.database.session import DatabaseManager
from app.integrations.redis.client import RedisManager
from app.main import create_app
from httpx import ASGITransport
from sqlalchemy import text


@pytest.mark.integration
async def test_postgres_session_and_transaction_lifecycle(
    live_db_manager: DatabaseManager,
) -> None:
    async with live_db_manager.session() as session:
        value = (await session.execute(text("SELECT 1"))).scalar_one()
        assert value == 1

    # Verify transaction context manager rolls back on error cleanly
    with pytest.raises(RuntimeError, match="forced rollback"):
        async with live_db_manager.transaction() as session:
            await session.execute(text("SELECT 1"))
            raise RuntimeError("forced rollback")


@pytest.mark.integration
async def test_alembic_upgrade_downgrade_roundtrip_and_pgvector(
    test_settings: Settings,
    live_db_manager: DatabaseManager,
) -> None:
    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option("sqlalchemy.url", test_settings.sqlalchemy_database_url)

    # Ensure upgrade head succeeds cleanly
    await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

    async with live_db_manager.session() as session:
        ext_ver = (
            await session.execute(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            )
        ).scalar_one_or_none()
        assert ext_ver is not None

        vec_res = (await session.execute(text("SELECT '[1,2,3]'::vector::text"))).scalar_one()
        assert vec_res == "[1,2,3]"

    # Verify downgrade -1 removes M4 schema and M4 permissions cleanly while M3 remains
    await asyncio.to_thread(command.downgrade, alembic_cfg, "-1")
    async with live_db_manager.session() as session:
        resumes_table = (
            await session.execute(text("SELECT to_regclass('public.resume_documents')"))
        ).scalar_one_or_none()
        assert resumes_table is None
        m3_perm_count = (
            await session.execute(text("SELECT COUNT(*) FROM permissions"))
        ).scalar_one()
        assert m3_perm_count == 36

    # Verify downgrade -1 removes M3 schema and M3 permissions cleanly while M2 remains
    await asyncio.to_thread(command.downgrade, alembic_cfg, "-1")
    async with live_db_manager.session() as session:
        jobs_table = (
            await session.execute(text("SELECT to_regclass('public.jobs')"))
        ).scalar_one_or_none()
        assert jobs_table is None
        m2_perm_count = (
            await session.execute(text("SELECT COUNT(*) FROM permissions"))
        ).scalar_one()
        assert m2_perm_count == 19

    # Verify downgrade -1 removes M2 schema cleanly while M1 pgvector remains
    await asyncio.to_thread(command.downgrade, alembic_cfg, "-1")
    async with live_db_manager.session() as session:
        ext_after_m2_down = (
            await session.execute(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            )
        ).scalar_one_or_none()
        assert ext_after_m2_down is not None
        users_table = (
            await session.execute(text("SELECT to_regclass('public.users')"))
        ).scalar_one_or_none()
        assert users_table is None

    # Verify downgrade to base removes pgvector, then re-upgrade head restores all
    await asyncio.to_thread(command.downgrade, alembic_cfg, "base")
    async with live_db_manager.session() as session:
        ext_after_base = (
            await session.execute(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            )
        ).scalar_one_or_none()
        assert ext_after_base is None

    await asyncio.to_thread(command.upgrade, alembic_cfg, "head")
    async with live_db_manager.session() as session:
        role_count = (await session.execute(text("SELECT COUNT(*) FROM roles"))).scalar_one()
        perm_count = (await session.execute(text("SELECT COUNT(*) FROM permissions"))).scalar_one()
        jobs_restored = (
            await session.execute(text("SELECT to_regclass('public.jobs')"))
        ).scalar_one_or_none()
        resumes_restored = (
            await session.execute(text("SELECT to_regclass('public.resume_documents')"))
        ).scalar_one_or_none()
        assert role_count == 5
        assert perm_count == 52
        assert jobs_restored == "jobs"
        assert resumes_restored == "resume_documents"
    ok, _, detail = await live_db_manager.check_health(timeout_seconds=2.0, verify_pgvector=True)
    assert ok is True, detail


@pytest.mark.integration
async def test_readiness_endpoint_against_live_postgres_and_redis(
    test_settings: Settings,
    live_db_manager: DatabaseManager,
    live_redis_manager: RedisManager,
) -> None:
    _ = (live_db_manager, live_redis_manager)
    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option("sqlalchemy.url", test_settings.sqlalchemy_database_url)
    await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

    app = create_app(settings=test_settings)
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            resp = await client.get("/api/v1/health/ready")
            assert resp.status_code == 200
            body = resp.json()
            assert body["status"] == "healthy"
            assert body["checks"]["database"]["status"] == "healthy"
            assert body["checks"]["redis"]["status"] == "healthy"
