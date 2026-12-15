# Development & Testing Workflow

## Local Python Setup (Python 3.12+)

### Linux / WSL (bash)
```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements-dev.txt
cp .env.example .env
```

Or using `uv`:
```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -r requirements-dev.txt
```

### Windows PowerShell
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

## Running the API Locally

**Linux / WSL:**
```bash
uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --reload
```

**Windows PowerShell:**
```powershell
.\.venv\Scripts\uvicorn.exe app.main:create_app --factory --host 127.0.0.1 --port 8000 --reload
```

## Running Tests (`pytest`)

- **Unit & API tests (no external DB/Redis required):**
  ```bash
  pytest -m "unit or api"
  ```
- **Full suite including PostgreSQL 16 + pgvector and Redis integration tests:**
  Set isolated test URLs (never target production databases):

  **Linux / WSL:**
  ```bash
  export TEST_DATABASE_URL="postgresql+asyncpg://recruitment_app:change_me_postgres_password@localhost:5432/recruitment_test"
  export TEST_REDIS_URL="redis://:change_me_redis_password@localhost:6379/15"
  pytest
  ```

  **Windows PowerShell:**
  ```powershell
  $env:TEST_DATABASE_URL="postgresql+asyncpg://recruitment_app:change_me_postgres_password@localhost:5432/recruitment_test"
  $env:TEST_REDIS_URL="redis://:change_me_redis_password@localhost:6379/15"
  pytest
  ```

## Linting, Formatting, and Type Checking

```bash
ruff check .
ruff format --check .
mypy app
```

To auto-format code:
```bash
ruff format .
ruff check --fix .
```

## Dependency Upgrade Policy

All direct runtime and development dependencies are pinned in `pyproject.toml`, `requirements.txt`, and `requirements-dev.txt`. When upgrading:
1. Update the pinned version in `pyproject.toml`, `requirements.txt`, and `requirements-dev.txt` together.
2. Run `ruff check .`, `mypy app`, `pytest`, and `docker compose build`.
3. Verify Alembic `upgrade head` and `downgrade -1` against a fresh PostgreSQL 16 container.
