"""Unit tests for shared utilities, database pool guards, and module boundaries."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from app.common.pagination import PaginationParams
from app.core.security import mask_secret, sanitize_header_identifier
from app.database.session import DatabaseManager
from app.modules.registry import PLANNED_MODULES


@pytest.mark.unit
def test_header_identifier_sanitization() -> None:
    assert sanitize_header_identifier("req-abc_123.xyz") == "req-abc_123.xyz"
    assert sanitize_header_identifier("bad\r\ninjection") is None
    assert sanitize_header_identifier("has spaces") is None
    assert sanitize_header_identifier("x" * 200) is None
    assert sanitize_header_identifier(None) is None


@pytest.mark.unit
def test_mask_secret_helper() -> None:
    assert mask_secret(None) == "<unset>"
    assert mask_secret("supersecret") == "***"


@pytest.mark.unit
def test_database_manager_uninitialized_health_is_false(test_settings) -> None:
    db = DatabaseManager(test_settings)
    # Sync check of runtime guard before startup
    with pytest.raises(RuntimeError, match="not been started"):
        _ = db.engine


@pytest.mark.unit
def test_pagination_and_module_registry() -> None:
    page = PaginationParams(limit=50, offset=10)
    assert page.limit == 50
    assert len(PLANNED_MODULES) >= 6


@pytest.mark.unit
def test_core_common_database_do_not_import_api_or_services() -> None:
    forbidden_prefixes = ("app.api", "app.services", "app.modules", "app.workers")
    for layer in ("core", "common", "database"):
        for py_file in Path("app", layer).rglob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        assert not alias.name.startswith(
                            forbidden_prefixes
                        ), f"Boundary violation in {py_file}: imports {alias.name}"
                elif isinstance(node, ast.ImportFrom) and node.module:
                    assert not node.module.startswith(
                        forbidden_prefixes
                    ), f"Boundary violation in {py_file}: imports {node.module}"
