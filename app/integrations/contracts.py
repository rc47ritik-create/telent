"""Clean structural contracts for future external integrations (M4, M9, M10).

Milestone 1 defines only typed protocol boundaries without implementing business logic
or prematurely coupling to specific external SDKs.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class LLMProviderProtocol(Protocol):
    """Future M7/M8/M9 extension point for NVIDIA/LLM inference providers."""

    async def generate_structured(
        self,
        *,
        prompt: str,
        schema: dict[str, Any],
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        """Generate a schema-constrained model response."""
        ...


@runtime_checkable
class ASRProviderProtocol(Protocol):
    """Future M9/M10 extension point for streaming speech recognition."""

    async def transcribe_chunk(self, audio_bytes: bytes, *, sample_rate_hz: int) -> str:
        """Transcribe an audio segment."""
        ...


@runtime_checkable
class TTSProviderProtocol(Protocol):
    """Future M9/M10 extension point for neural speech synthesis."""

    async def synthesize(self, text: str, *, voice_id: str) -> bytes:
        """Synthesize text into audio bytes."""
        ...


@runtime_checkable
class AvatarSessionProtocol(Protocol):
    """Future M10 extension point for real-time avatar session orchestration."""

    async def open_session(self, *, interview_id: str) -> dict[str, Any]:
        """Provision a real-time avatar session descriptor."""
        ...


@runtime_checkable
class EmailIngestionProviderProtocol(Protocol):
    """Future M4 extension point for inbound candidate email/resume ingestion."""

    async def fetch_unread_batches(self, *, limit: int = 25) -> list[dict[str, Any]]:
        """Retrieve bounded batches of unprocessed inbound messages."""
        ...


@runtime_checkable
class ObjectStorageProtocol(Protocol):
    """Future M4/M8 extension point for encrypted resume & media blob storage."""

    async def put_object(self, *, key: str, data: bytes, content_type: str) -> str:
        """Store an object and return its internal storage reference."""
        ...
