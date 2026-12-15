"""Verify Alembic migration revision and pgvector availability."""

from __future__ import annotations

import asyncio

from app.core.config import load_settings
from app.database.session import DatabaseManager
from sqlalchemy import text


async def main() -> int:
    """Print applied Alembic revision and pgvector version."""
    settings = load_settings()
    db = DatabaseManager(settings)
    await db.startup()
    try:
        async with db.engine.connect() as conn:
            ext = await conn.execute(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            )
            ext_version = ext.scalar()
            rev_result = await conn.execute(text("SELECT version_num FROM alembic_version"))
            revisions = [row[0] for row in rev_result.fetchall()]
            print(f"alembic_revisions={revisions} pgvector_version={ext_version}")
            return 0 if (ext_version is not None and len(revisions) > 0) else 1
    finally:
        await db.shutdown()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
