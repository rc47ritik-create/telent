# Database & Migration Guide

## Engine & Pooling Configuration

- **Engine**: PostgreSQL 16 (`pgvector/pgvector:pg16` in Docker Compose).
- **Driver**: `asyncpg` (`postgresql+asyncpg://...`) via SQLAlchemy 2.x async engine (`app/database/session.py`).
- **Pooling**: Controlled via `DB_POOL_SIZE` (default `10`), `DB_MAX_OVERFLOW` (default `20`), `DB_POOL_TIMEOUT_SECONDS` (default `10.0`), `DB_POOL_RECYCLE_SECONDS` (default `1800`), `pool_pre_ping=True`, and `DB_COMMAND_TIMEOUT_SECONDS` (default `15.0`).
- **Schema Conventions**: `app/database/base.py` configures explicit naming conventions (`ix`, `uq`, `ck`, `fk`, `pk`) and provides `UUIDPrimaryKeyMixin`, `TimestampMixin`, and `OrganizationScopedMixin` for future domain tables.

## Alembic Migrations

`alembic/env.py` resolves the database URL dynamically from `app.core.config.get_settings()` (never hardcoded in `alembic.ini`) and inspects `Base.metadata`.

Initial migration (`alembic/versions/20261215_0001_enable_pgvector_and_core_infra.py`):
- `upgrade()`: Enables `vector` (`pgvector`) and `pgcrypto` extensions idempotently.
- `downgrade()`: Drops `vector` and `pgcrypto` extensions cleanly.

### Running Migrations

**Inside Docker Compose (Linux/WSL & Windows PowerShell):**
```bash
docker compose exec api alembic upgrade head
docker compose exec api alembic current
docker compose exec api alembic downgrade -1
docker compose exec api alembic upgrade head
```

**Local Virtual Environment (Linux/WSL):**
```bash
alembic upgrade head
alembic downgrade -1
```

**Local Virtual Environment (Windows PowerShell):**
```powershell
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\alembic.exe downgrade -1
```

### Verifying `pgvector`

```bash
python -m scripts.check_migrations
```
Or directly via `psql`:
```sql
SELECT extname, extversion FROM pg_extension WHERE extname IN ('vector', 'pgcrypto');
SELECT '[1,2,3]'::vector;
```
