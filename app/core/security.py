"""Security primitives and Milestone 2 extension points (no JWT/RBAC logic in M1)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable
from uuid import UUID

_SAFE_HEADER_ID_RE = re.compile(r"^[A-Za-z0-9._\-]{1,128}$")


def sanitize_header_identifier(raw_value: str | None) -> str | None:
    """Validate incoming request/correlation ID headers to prevent log/header injection."""
    if raw_value is None:
        return None
    candidate = raw_value.strip()
    if not candidate or not _SAFE_HEADER_ID_RE.match(candidate):
        return None
    return candidate


def mask_secret(value: str | None, *, visible_chars: int = 0) -> str:
    """Mask secret strings before any diagnostic display."""
    if not value:
        return "<unset>"
    if visible_chars <= 0 or len(value) <= visible_chars * 2:
        return "***"
    return f"{value[:visible_chars]}...{value[-visible_chars:]}"


@dataclass(frozen=True, slots=True)
class AuthContext:
    """Extension point for Milestone 2 authentication & organization-scoped RBAC.

    M1 initializes unauthenticated anonymous contexts; M2 will populate verified
    actor claims and tenant/organization boundaries from custom JWT validation.
    """

    is_authenticated: bool = False
    actor_id: UUID | None = None
    organization_id: UUID | None = None
    roles: tuple[str, ...] = field(default_factory=tuple)


@runtime_checkable
class AuthContextResolver(Protocol):
    """Protocol implemented in M2 to resolve AuthContext from incoming requests."""

    async def resolve(self, authorization_header: str | None) -> AuthContext:
        """Resolve and validate caller identity and tenant scope."""
        ...
