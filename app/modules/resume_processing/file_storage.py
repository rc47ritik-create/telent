"""Object storage abstraction (local confined filesystem & S3-compatible) and malware scanning."""

from __future__ import annotations

import asyncio
import os
import socket
import struct
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, runtime_checkable
from uuid import UUID

import boto3
from botocore.config import Config as BotoConfig

from app.core.config import Settings
from app.core.exceptions import ResourceNotFoundError
from app.integrations.email.oauth import CredentialCipher
from app.modules.resume_processing.models import MalwareScanStatus

# Standard harmless EICAR test string (split so static scanners do not flag source)
_EICAR_PREFIX = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$"
_EICAR_SUFFIX = b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
EICAR_SIGNATURE = _EICAR_PREFIX + _EICAR_SUFFIX


@dataclass(frozen=True, slots=True)
class StoredBlobDescriptor:
    """Storage reference returned after persisting a resume blob."""

    backend: str
    storage_key: str
    is_encrypted_at_rest: bool


@dataclass(frozen=True, slots=True)
class MalwareScanResult:
    """Explicit outcome of malware scanning."""

    status: MalwareScanStatus
    detail: str
    scanned_at: datetime


@runtime_checkable
class ObjectStorageProvider(Protocol):
    """Storage provider interface decoupled from local filesystem or S3/MinIO specifics."""

    backend_name: str

    async def put_bytes(
        self, *, storage_key: str, data: bytes, content_type: str
    ) -> StoredBlobDescriptor:
        """Persist bytes safely under an internal server-generated storage key."""
        ...

    async def get_bytes(self, *, storage_key: str, is_encrypted: bool = False) -> bytes:
        """Retrieve stored file bytes cleanly."""
        ...

    async def delete_bytes(self, *, storage_key: str) -> None:
        """Delete a stored object if present."""
        ...


@runtime_checkable
class MalwareScannerProvider(Protocol):
    """Pluggable antivirus / malware scanning boundary."""

    async def scan_bytes(self, *, data: bytes, filename: str) -> MalwareScanResult:
        """Scan file content; must never silently claim clean when scanner is unavailable."""
        ...


def build_resume_storage_key(
    *, organization_id: UUID, document_id: UUID, sanitized_filename: str
) -> str:
    """Build deterministic server-controlled storage key (never uses raw user paths)."""
    now = datetime.now(tz=UTC)
    safe_name = os.path.basename(sanitized_filename).replace("/", "_").replace("\\", "_")
    return f"orgs/{organization_id}/resumes/{now:%Y}/{now:%m}/{document_id}/{safe_name}"


class LocalFilesystemStorageProvider:
    """Local object storage strictly confined inside configured root directory."""

    backend_name = "local"

    def __init__(
        self,
        *,
        root_dir: str,
        encryption_secret: str | None = None,
    ) -> None:
        self._root = os.path.realpath(root_dir)
        os.makedirs(self._root, exist_ok=True)
        self._cipher = CredentialCipher(encryption_secret) if encryption_secret else None

    def _resolve_safe_path(self, storage_key: str) -> str:
        clean_key = storage_key.lstrip("/")
        candidate = os.path.realpath(os.path.join(self._root, clean_key))
        if not candidate.startswith(self._root + os.sep):
            raise ValueError("Unsafe storage key rejected outside confined storage root.")
        return candidate

    async def put_bytes(
        self, *, storage_key: str, data: bytes, content_type: str
    ) -> StoredBlobDescriptor:
        _ = content_type
        target = self._resolve_safe_path(storage_key)

        def _write() -> bool:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            payload = data
            encrypted = False
            if self._cipher is not None:
                import base64

                token = self._cipher.encrypt(base64.b64encode(data).decode("ascii"))
                payload = token.encode("utf-8")
                encrypted = True
            Path(target).write_bytes(payload)
            return encrypted

        is_encrypted = await asyncio.to_thread(_write)
        return StoredBlobDescriptor(
            backend=self.backend_name,
            storage_key=storage_key,
            is_encrypted_at_rest=is_encrypted,
        )

    async def get_bytes(self, *, storage_key: str, is_encrypted: bool = False) -> bytes:
        target = self._resolve_safe_path(storage_key)

        def _read() -> bytes:
            if not os.path.exists(target):
                raise ResourceNotFoundError("Stored resume file not found in object storage.")
            raw = Path(target).read_bytes()
            if is_encrypted:
                if self._cipher is None:
                    raise RuntimeError("Encrypted resume cannot be decrypted without cipher.")
                import base64

                decoded_b64 = self._cipher.decrypt(raw.decode("utf-8"))
                return base64.b64decode(decoded_b64)
            return raw

        return await asyncio.to_thread(_read)

    async def delete_bytes(self, *, storage_key: str) -> None:
        target = self._resolve_safe_path(storage_key)

        def _delete() -> None:
            if os.path.exists(target):
                os.remove(target)

        await asyncio.to_thread(_delete)


class S3StorageProvider:
    """S3-compatible (AWS S3 / MinIO) object storage adapter using boto3."""

    backend_name = "s3"

    def __init__(self, settings: Settings) -> None:
        self._bucket = settings.S3_BUCKET_NAME
        self._client: Any = boto3.client(
            "s3",
            endpoint_url=settings.S3_ENDPOINT_URL or None,
            region_name=settings.S3_REGION,
            aws_access_key_id=(
                settings.S3_ACCESS_KEY_ID.get_secret_value()
                if settings.S3_ACCESS_KEY_ID
                else None
            ),
            aws_secret_access_key=(
                settings.S3_SECRET_ACCESS_KEY.get_secret_value()
                if settings.S3_SECRET_ACCESS_KEY
                else None
            ),
            use_ssl=settings.S3_USE_SSL,
            config=BotoConfig(s3={"addressing_style": "path"}),
        )

    async def put_bytes(
        self, *, storage_key: str, data: bytes, content_type: str
    ) -> StoredBlobDescriptor:
        def _put() -> None:
            self._client.put_object(
                Bucket=self._bucket,
                Key=storage_key,
                Body=data,
                ContentType=content_type,
                ServerSideEncryption="AES256",
            )

        await asyncio.to_thread(_put)
        return StoredBlobDescriptor(
            backend=self.backend_name,
            storage_key=storage_key,
            is_encrypted_at_rest=True,
        )

    async def get_bytes(self, *, storage_key: str, is_encrypted: bool = False) -> bytes:
        _ = is_encrypted

        def _get() -> bytes:
            try:
                resp = self._client.get_object(Bucket=self._bucket, Key=storage_key)
                return bytes(resp["Body"].read())
            except Exception as exc:
                raise ResourceNotFoundError("Resume object not found in S3 storage.") from exc

        return await asyncio.to_thread(_get)

    async def delete_bytes(self, *, storage_key: str) -> None:
        def _delete() -> None:
            self._client.delete_object(Bucket=self._bucket, Key=storage_key)

        await asyncio.to_thread(_delete)


class PolicyMalwareScanner:
    """ClamAV TCP INSTREAM scanner with explicit quarantine fallback when scanner is unavailable."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _scan_clamav_sync(self, data: bytes) -> MalwareScanResult:
        host = self._settings.CLAMAV_HOST
        port = self._settings.CLAMAV_PORT
        timeout = self._settings.CLAMAV_TIMEOUT_SECONDS
        now = datetime.now(tz=UTC)
        if not host:
            return MalwareScanResult(
                status=MalwareScanStatus.QUARANTINED,
                detail="ClamAV host is not configured; file quarantined pending malware scan.",
                scanned_at=now,
            )
        try:
            with socket.create_connection((host, port), timeout=timeout) as sock:
                sock.settimeout(timeout)
                sock.sendall(b"zINSTREAM\x00")
                chunk_size = 65536
                for idx in range(0, len(data), chunk_size):
                    chunk = data[idx : idx + chunk_size]
                    sock.sendall(struct.pack("!I", len(chunk)) + chunk)
                sock.sendall(struct.pack("!I", 0))
                response = sock.recv(4096).decode("utf-8", errors="replace").strip("\x00 \r\n")
            if response.endswith("OK"):
                return MalwareScanResult(
                    status=MalwareScanStatus.CLEAN,
                    detail="ClamAV scan clean.",
                    scanned_at=now,
                )
            if "FOUND" in response:
                return MalwareScanResult(
                    status=MalwareScanStatus.INFECTED,
                    detail=f"Malware detected: {response[:200]}",
                    scanned_at=now,
                )
            return MalwareScanResult(
                status=MalwareScanStatus.QUARANTINED,
                detail=f"Unexpected malware scanner response: {response[:200]}",
                scanned_at=now,
            )
        except OSError as exc:
            return MalwareScanResult(
                status=MalwareScanStatus.QUARANTINED,
                detail=f"Malware scanner unavailable ({type(exc).__name__}); file quarantined.",
                scanned_at=now,
            )

    async def scan_bytes(self, *, data: bytes, filename: str) -> MalwareScanResult:
        _ = filename
        now = datetime.now(tz=UTC)
        if EICAR_SIGNATURE in data:
            return MalwareScanResult(
                status=MalwareScanStatus.INFECTED,
                detail="EICAR test malware signature detected.",
                scanned_at=now,
            )

        policy = self._settings.MALWARE_SCAN_POLICY
        if policy == "clamav":
            return await asyncio.to_thread(self._scan_clamav_sync, data)
        if policy == "allow_unscanned_dev":
            return MalwareScanResult(
                status=MalwareScanStatus.CLEAN,
                detail="Development scan policy: EICAR signature negative (ClamAV disabled).",
                scanned_at=now,
            )
        return MalwareScanResult(
            status=MalwareScanStatus.QUARANTINED,
            detail="Malware scanner unavailable; quarantined under fail-closed security policy.",
            scanned_at=now,
        )


def build_object_storage_provider(settings: Settings) -> ObjectStorageProvider:
    """Instantiate configured ObjectStorageProvider."""
    if settings.RESUME_STORAGE_BACKEND == "s3":
        return S3StorageProvider(settings)
    return LocalFilesystemStorageProvider(
        root_dir=settings.RESUME_LOCAL_STORAGE_PATH,
        encryption_secret=settings.effective_email_token_encryption_secret,
    )
