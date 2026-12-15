"""Shared structural protocols for lifecycle-managed infrastructure and health checks."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class LifecycleManaged(Protocol):
    """Protocol for infrastructure components with explicit startup and shutdown hooks."""

    async def startup(self) -> None:
        """Initialize connections or pools."""
        ...

    async def shutdown(self) -> None:
        """Close connections and release resources cleanly."""
        ...


@runtime_checkable
class HealthCheckable(Protocol):
    """Protocol for dependency health probes returning status and latency."""

    async def check_health(self, timeout_seconds: float) -> tuple[bool, float, str | None]:
        """Return (is_healthy, latency_ms, optional_safe_detail)."""
        ...
