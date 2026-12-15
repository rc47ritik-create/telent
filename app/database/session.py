"""Async PostgreSQL session management, pooling, transactions, and health probes."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings

logger = logging.getLogger("app.database")


class DatabaseManager:
    """Lifecycle-managed async SQLAlchemy engine and session factory."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._engine: AsyncEngine | None = None
        self._session_factory: async_sessionmaker[AsyncSession] | None = None

    @property
    def engine(self) -> AsyncEngine:
        """Return initialized AsyncEngine or raise RuntimeError."""
        if self._engine is None:
            raise RuntimeError("DatabaseManager has not been started.")
        return self._engine

    @property
    def session_factory(self) -> async_sessionmaker[AsyncSession]:
        """Return initialized async_sessionmaker or raise RuntimeError."""
        if self._session_factory is None:
            raise RuntimeError("DatabaseManager has not been started.")
        return self._session_factory

    async def startup(self) -> None:
        """Create the async connection pool and session factory."""
        if self._engine is not None:
            return

        self._engine = create_async_engine(
            self._settings.sqlalchemy_database_url,
            echo=self._settings.DB_ECHO,
            pool_size=self._settings.DB_POOL_SIZE,
            max_overflow=self._settings.DB_MAX_OVERFLOW,
            pool_timeout=self._settings.DB_POOL_TIMEOUT_SECONDS,
            pool_recycle=self._settings.DB_POOL_RECYCLE_SECONDS,
            pool_pre_ping=True,
            connect_args={
                "command_timeout": self._settings.DB_COMMAND_TIMEOUT_SECONDS,
                "server_settings": {"application_name": self._settings.SERVICE_NAME},
            },
        )
        self._session_factory = async_sessionmaker(
            bind=self._engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
        logger.info(
            "database.pool.initialized",
            extra={
                "pool_size": self._settings.DB_POOL_SIZE,
                "max_overflow": self._settings.DB_MAX_OVERFLOW,
            },
        )

    async def shutdown(self) -> None:
        """Dispose connection pool cleanly on application shutdown."""
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None
            self._session_factory = None
            logger.info("database.pool.disposed")

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """Provide a request-scoped AsyncSession with rollback on unhandled exceptions."""
        async with self.session_factory() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[AsyncSession]:
        """Provide an explicit transactional scope (commits on success, rolls back on error)."""
        async with self.session_factory() as session:
            try:
                async with session.begin():
                    yield session
            except Exception:
                await session.rollback()
                raise

    async def check_health(
        self,
        timeout_seconds: float,
        *,
        verify_pgvector: bool = True,
    ) -> tuple[bool, float, str | None]:
        """Execute a bounded readiness check verifying PostgreSQL and pgvector availability."""
        start = time.perf_counter()
        if self._engine is None:
            return False, 0.0, "Database pool is not initialized."

        async def _probe() -> tuple[bool, str | None]:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
                if verify_pgvector:
                    result = await conn.execute(
                        text(
                            "SELECT EXISTS ("
                            "SELECT 1 FROM pg_extension WHERE extname = 'vector'"
                            ")"
                        )
                    )
                    has_vector = bool(result.scalar())
                    if not has_vector:
                        return False, "pgvector extension is not enabled."
            return True, "ok"

        try:
            healthy, detail = await asyncio.wait_for(_probe(), timeout=timeout_seconds)
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            return healthy, latency_ms, detail
        except TimeoutError:
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            logger.warning("database.health_check.timeout", extra={"latency_ms": latency_ms})
            return False, latency_ms, "Database health check timed out."
        except Exception as exc:
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            logger.warning(
                "database.health_check.failed",
                extra={"latency_ms": latency_ms, "error_type": type(exc).__name__},
            )
            return False, latency_ms, "Database connection failed."
