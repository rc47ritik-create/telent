"""Resume file validation: filename sanitization, magic-byte verification, and zip-bomb defense."""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath

from defusedxml import ElementTree as DefusedET

SUPPORTED_RESUME_EXTENSIONS: frozenset[str] = frozenset({"pdf", "docx", "doc", "txt", "rtf"})

EXTENSION_TO_MIME: dict[str, str] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "doc": "application/msword",
    "txt": "text/plain",
    "rtf": "application/rtf",
}

_MAX_DOCX_ENTRIES = 500
_MAX_DOCX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024  # 50 MB
_MAX_DOCX_COMPRESSION_RATIO = 50.0
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class FileValidationError(Exception):
    """Raised when uploaded file violates size, format, magic-byte, or safety checks."""

    def __init__(self, code: str, message: str, *, unsupported_format: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.unsupported_format = unsupported_format


@dataclass(frozen=True, slots=True)
class ValidatedResumeFile:
    """Validated file metadata and SHA-256 digest."""

    original_filename: str
    sanitized_filename: str
    file_extension: str
    declared_mime_type: str
    detected_mime_type: str
    file_size_bytes: int
    checksum_sha256: str


def sanitize_filename(raw_filename: str | None, *, fallback_ext: str | None = None) -> str:
    """Strip directory traversal components and unsafe characters from a filename."""
    cleaned = (raw_filename or "").replace("\x00", "").replace("\\", "/")
    base = PurePosixPath(cleaned).name.strip()
    if not base or base in {".", ".."}:
        ext = f".{fallback_ext}" if fallback_ext else ""
        return f"resume{ext}"

    stem = PurePosixPath(base).stem
    suffix = PurePosixPath(base).suffix.lower()
    safe_stem = _SAFE_FILENAME_RE.sub("_", stem).strip("._-") or "resume"
    safe_suffix = re.sub(r"[^.a-z0-9]", "", suffix)
    if not safe_suffix and fallback_ext:
        safe_suffix = f".{fallback_ext}"
    result = f"{safe_stem[:180]}{safe_suffix[:16]}"
    return result[:255]


def _validate_docx_archive(data: bytes) -> None:
    """Inspect OOXML zip container safely against zip-bombs and disguised archives."""
    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            infos = zf.infolist()
            if not infos:
                raise FileValidationError("INVALID_DOCX", "DOCX archive is empty.")
            if len(infos) > _MAX_DOCX_ENTRIES:
                raise FileValidationError(
                    "ZIP_BOMB_SUSPECTED", "DOCX archive contains too many entries."
                )

            total_uncompressed = 0
            names: set[str] = set()
            for info in infos:
                if ".." in info.filename or info.filename.startswith("/"):
                    raise FileValidationError(
                        "INVALID_DOCX_PATH", "DOCX archive contains unsafe member paths."
                    )
                names.add(info.filename)
                total_uncompressed += max(0, info.file_size)
                if total_uncompressed > _MAX_DOCX_UNCOMPRESSED_BYTES:
                    raise FileValidationError(
                        "ZIP_BOMB_SUSPECTED",
                        "DOCX uncompressed payload exceeds safety threshold.",
                    )
                if info.compress_size > 0:
                    ratio = info.file_size / info.compress_size
                    if ratio > _MAX_DOCX_COMPRESSION_RATIO and info.file_size > 1_048_576:
                        raise FileValidationError(
                            "ZIP_BOMB_SUSPECTED",
                            "DOCX compression ratio exceeds safety threshold.",
                        )

            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                raise FileValidationError(
                    "INVALID_DOCX_STRUCTURE",
                    "File is a ZIP archive but missing required DOCX document structure.",
                )

            # Parse core XML with defusedxml to block XML bombs / XXE entities.
            with zf.open("word/document.xml") as doc_stream:
                xml_bytes = doc_stream.read(_MAX_DOCX_UNCOMPRESSED_BYTES)
                DefusedET.fromstring(xml_bytes)
    except FileValidationError:
        raise
    except (zipfile.BadZipFile, DefusedET.DefusedXmlException, Exception) as exc:
        raise FileValidationError(
            "CORRUPTED_DOCX", "Uploaded DOCX file is corrupted or malformed."
        ) from exc


def _validate_plain_text(data: bytes) -> None:
    if b"\x00" in data:
        raise FileValidationError(
            "BINARY_AS_TEXT", "Binary data detected inside plain text resume."
        )
    decoded: str | None = None
    for enc in ("utf-8-sig", "utf-16", "latin-1"):
        try:
            decoded = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if decoded is None or not decoded.strip():
        raise FileValidationError("EMPTY_TEXT_FILE", "Text resume file contains no readable text.")


def validate_resume_bytes(
    *,
    filename: str | None,
    declared_mime_type: str | None,
    content_bytes: bytes,
    max_file_size_bytes: int,
) -> ValidatedResumeFile:
    """Validate file size, extension, magic bytes, container safety, and compute SHA-256."""
    size = len(content_bytes)
    if size <= 0:
        raise FileValidationError("EMPTY_FILE", "Uploaded file is empty (0 bytes).")
    if size > max_file_size_bytes:
        raise FileValidationError(
            "FILE_TOO_LARGE",
            f"File exceeds maximum allowed size of {max_file_size_bytes} bytes.",
        )

    sanitized = sanitize_filename(filename)
    ext = PurePosixPath(sanitized).suffix.lstrip(".").lower()
    if ext not in SUPPORTED_RESUME_EXTENSIONS:
        raise FileValidationError(
            "UNSUPPORTED_FORMAT",
            f"Unsupported resume format '.{ext or 'unknown'}'. Allowed: PDF, DOCX, DOC, TXT, RTF.",
            unsupported_format=True,
        )

    # Reject obvious native executable / script headers regardless of extension.
    if content_bytes.startswith((b"MZ", b"\x7fELF", b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa\xce")):
        raise FileValidationError(
            "EXECUTABLE_REJECTED",
            "Executable binary content is not permitted.",
        )

    if ext == "pdf":
        head = content_bytes[:1024].lstrip()
        if not head.startswith(b"%PDF-"):
            raise FileValidationError(
                "MAGIC_BYTE_MISMATCH",
                "File extension is .pdf but content does not match PDF signature.",
            )
    elif ext == "docx":
        if not content_bytes.startswith((b"PK\x03\x04", b"PK\x05\x06")):
            raise FileValidationError(
                "MAGIC_BYTE_MISMATCH",
                "File extension is .docx but content is not a valid OOXML archive.",
            )
        _validate_docx_archive(content_bytes)
    elif ext == "doc":
        if not content_bytes.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            raise FileValidationError(
                "MAGIC_BYTE_MISMATCH",
                "File extension is .doc but content is not an OLE2 Compound Document.",
            )
    elif ext == "rtf":
        if not content_bytes[:64].lstrip().startswith(b"{\\rtf"):
            raise FileValidationError(
                "MAGIC_BYTE_MISMATCH",
                "File extension is .rtf but content does not match RTF header.",
            )
    elif ext == "txt":
        _validate_plain_text(content_bytes)

    digest = hashlib.sha256(content_bytes).hexdigest()
    normalized_declared = (
        (declared_mime_type or "application/octet-stream").split(";", 1)[0].strip()
    )
    return ValidatedResumeFile(
        original_filename=(filename or sanitized)[:255],
        sanitized_filename=sanitized,
        file_extension=ext,
        declared_mime_type=normalized_declared[:255],
        detected_mime_type=EXTENSION_TO_MIME[ext],
        file_size_bytes=size,
        checksum_sha256=digest,
    )
