"""Multi-format resume text extraction (PDF, DOCX, DOC safe fallback, RTF, TXT) + OCR trigger."""

from __future__ import annotations

import asyncio
import contextlib
import io
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import docx
from pypdf import PdfReader
from striprtf.striprtf import rtf_to_text

from app.core.config import Settings
from app.modules.resume_processing.models import ExtractionMethod
from app.modules.resume_processing.ocr import OCRProvider

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_WORD_CHAR_RE = re.compile(r"[A-Za-z0-9\u0900-\u097F]")


class ExtractionFailedError(Exception):
    """Raised when a document is corrupted, encrypted, or unreadable."""


class ManualReviewExtractionError(Exception):
    """Raised when a document cannot be reliably extracted (e.g. legacy .doc or missing OCR)."""


@dataclass(frozen=True, slots=True)
class ExtractedPage:
    """Single page of extracted text with provenance metadata."""

    page_number: int
    text: str
    ocr_used: bool = False
    confidence: float = 1.0


@dataclass(frozen=True, slots=True)
class DocumentExtractionResult:
    """Complete extracted text, per-page breakdown, quality metrics, and warnings."""

    method: ExtractionMethod
    pages: list[ExtractedPage]
    full_text: str
    detected_language: str
    ocr_used: bool
    ocr_confidence: float | None
    quality_score: float
    warnings: list[str] = field(default_factory=list)


def detect_language(text: str) -> str:
    """Detect English vs Hindi/Devanagari or multilingual text cleanly."""
    if not text.strip():
        return "unknown"
    has_devanagari = bool(_DEVANAGARI_RE.search(text))
    has_latin = bool(re.search(r"[A-Za-z]", text))
    if has_devanagari and has_latin:
        return "en+hi"
    if has_devanagari:
        return "hi"
    return "en"


def _compute_text_quality(text: str) -> float:
    cleaned = text.strip()
    if not cleaned:
        return 0.0
    meaningful = len(_WORD_CHAR_RE.findall(cleaned))
    ratio = meaningful / max(1, len(cleaned))
    length_factor = min(1.0, len(cleaned) / 300.0)
    return round(min(1.0, (ratio * 0.55 + length_factor * 0.45)), 3)


class DocumentExtractor:
    """Extracts readable Unicode text from PDF, DOCX, DOC, RTF, and TXT with OCR fallback."""

    def __init__(self, settings: Settings, ocr_provider: OCRProvider) -> None:
        self._settings = settings
        self._ocr = ocr_provider

    async def extract(
        self,
        *,
        file_extension: str,
        content_bytes: bytes,
        force_ocr: bool = False,
    ) -> DocumentExtractionResult:
        ext = file_extension.lower().lstrip(".")
        if ext == "pdf":
            return await self._extract_pdf(content_bytes, force_ocr=force_ocr)
        if ext == "docx":
            return await asyncio.to_thread(self._extract_docx, content_bytes)
        if ext == "doc":
            return await self._extract_doc_safe(content_bytes)
        if ext == "rtf":
            return await asyncio.to_thread(self._extract_rtf, content_bytes)
        if ext == "txt":
            return await asyncio.to_thread(self._extract_txt, content_bytes)
        raise ExtractionFailedError(f"Unsupported extension for extraction: {ext}")

    async def _extract_pdf(
        self, content_bytes: bytes, *, force_ocr: bool = False
    ) -> DocumentExtractionResult:
        def _read_pdf() -> tuple[list[ExtractedPage], list[bytes]]:
            try:
                reader = PdfReader(io.BytesIO(content_bytes), strict=False)
                if reader.is_encrypted:
                    raise ExtractionFailedError("Encrypted/password-protected PDF cannot be read.")
                page_count = len(reader.pages)
                if page_count == 0:
                    raise ExtractionFailedError("PDF contains zero pages.")
                pages: list[ExtractedPage] = []
                embedded_images: list[bytes] = []
                for idx, page in enumerate(reader.pages[: self._settings.OCR_MAX_PAGES], start=1):
                    txt = (page.extract_text() or "").strip()
                    pages.append(ExtractedPage(page_number=idx, text=txt, ocr_used=False))
                    with contextlib.suppress(Exception):
                        for img in getattr(page, "images", []):
                            if getattr(img, "data", None):
                                embedded_images.append(bytes(img.data))
                return pages, embedded_images
            except ExtractionFailedError:
                raise
            except Exception as exc:
                raise ExtractionFailedError("Corrupted or unreadable PDF document.") from exc

        pages, embedded_images = await asyncio.to_thread(_read_pdf)
        combined_text = "\n\n".join(p.text for p in pages if p.text).strip()
        warnings: list[str] = []

        # Trigger OCR if PDF appears scanned / lacks readable text layer or force_ocr requested
        if force_ocr or len(combined_text) < self._settings.OCR_MIN_TEXT_CHARS_THRESHOLD:
            if embedded_images and self._ocr.is_available():
                ocr_res = await self._ocr.extract_text_from_images(
                    embedded_images[: self._settings.OCR_MAX_PAGES],
                    languages=self._settings.OCR_LANGUAGES,
                )
                ocr_pages = [
                    ExtractedPage(
                        page_number=p.page_number,
                        text=p.text,
                        ocr_used=True,
                        confidence=p.confidence,
                    )
                    for p in ocr_res.pages
                ]
                ocr_text = "\n\n".join(p.text for p in ocr_pages if p.text).strip()
                if len(ocr_text) > len(combined_text):
                    if ocr_res.average_confidence < 0.5:
                        warnings.append("Low OCR confidence; human review recommended.")
                    return DocumentExtractionResult(
                        method=ExtractionMethod.OCR_TESSERACT,
                        pages=ocr_pages,
                        full_text=ocr_text,
                        detected_language=detect_language(ocr_text),
                        ocr_used=True,
                        ocr_confidence=ocr_res.average_confidence,
                        quality_score=_compute_text_quality(ocr_text),
                        warnings=warnings,
                    )
            if not combined_text:
                if not self._ocr.is_available():
                    raise ManualReviewExtractionError(
                        "Scanned PDF contains no embedded text and OCR engine is unavailable."
                    )
                raise ManualReviewExtractionError(
                    "PDF contains no extractable text or OCR-readable page images."
                )
            warnings.append("Extracted text is sparse; human verification recommended.")

        return DocumentExtractionResult(
            method=ExtractionMethod.PDF_TEXT,
            pages=pages,
            full_text=combined_text,
            detected_language=detect_language(combined_text),
            ocr_used=False,
            ocr_confidence=None,
            quality_score=_compute_text_quality(combined_text),
            warnings=warnings,
        )

    def _extract_docx(self, content_bytes: bytes) -> DocumentExtractionResult:
        try:
            document = docx.Document(io.BytesIO(content_bytes))
        except Exception as exc:
            raise ExtractionFailedError("Corrupted or invalid DOCX document.") from exc

        blocks: list[str] = []
        for para in document.paragraphs:
            txt = para.text.strip()
            if txt:
                blocks.append(txt)

        for table in document.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    blocks.append(" | ".join(dict.fromkeys(cells)))

        full_text = "\n".join(blocks).strip()
        if not full_text:
            raise ManualReviewExtractionError("DOCX document contains no readable text.")

        return DocumentExtractionResult(
            method=ExtractionMethod.DOCX_XML,
            pages=[ExtractedPage(page_number=1, text=full_text, ocr_used=False)],
            full_text=full_text,
            detected_language=detect_language(full_text),
            ocr_used=False,
            ocr_confidence=None,
            quality_score=_compute_text_quality(full_text),
        )

    async def _extract_doc_safe(self, content_bytes: bytes) -> DocumentExtractionResult:
        """Convert legacy .doc safely via isolated subprocess when converter binary exists."""
        antiword = shutil.which("antiword")
        soffice = shutil.which("soffice") or shutil.which("libreoffice")
        if not antiword and not soffice:
            raise ManualReviewExtractionError(
                "Legacy .doc converter is unavailable; routed to manual review."
            )

        def _convert() -> str:
            with tempfile.TemporaryDirectory(prefix="tp_doc_") as tmpdir:
                in_path = Path(tmpdir) / "input.doc"
                in_path.write_bytes(content_bytes)
                if antiword:
                    proc = subprocess.run(  # noqa: S603
                        [antiword, str(in_path)],
                        capture_output=True,
                        timeout=15,
                        check=False,
                    )
                    if proc.returncode == 0 and proc.stdout.strip():
                        return proc.stdout.decode("utf-8", errors="replace").strip()
                if soffice:
                    out_proc = subprocess.run(  # noqa: S603
                        [
                            soffice,
                            "--headless",
                            "--norestore",
                            "--convert-to",
                            "txt:Text",
                            "--outdir",
                            tmpdir,
                            str(in_path),
                        ],
                        capture_output=True,
                        timeout=25,
                        check=False,
                    )
                    txt_path = Path(tmpdir) / "input.txt"
                    if out_proc.returncode == 0 and txt_path.exists():
                        return txt_path.read_text(encoding="utf-8", errors="replace").strip()
            raise ManualReviewExtractionError(
                "Legacy .doc conversion produced no readable text; routed to manual review."
            )

        full_text = await asyncio.to_thread(_convert)
        return DocumentExtractionResult(
            method=ExtractionMethod.DOC_CONVERTED,
            pages=[ExtractedPage(page_number=1, text=full_text, ocr_used=False)],
            full_text=full_text,
            detected_language=detect_language(full_text),
            ocr_used=False,
            ocr_confidence=None,
            quality_score=_compute_text_quality(full_text),
        )

    def _extract_rtf(self, content_bytes: bytes) -> DocumentExtractionResult:
        try:
            raw_str = content_bytes.decode("utf-8", errors="replace")
            extracted = rtf_to_text(raw_str).strip()
        except Exception as exc:
            raise ExtractionFailedError("Corrupted or invalid RTF document.") from exc
        if not extracted:
            raise ManualReviewExtractionError("RTF document contains no readable text.")
        return DocumentExtractionResult(
            method=ExtractionMethod.RTF_TEXT,
            pages=[ExtractedPage(page_number=1, text=extracted, ocr_used=False)],
            full_text=extracted,
            detected_language=detect_language(extracted),
            ocr_used=False,
            ocr_confidence=None,
            quality_score=_compute_text_quality(extracted),
        )

    def _extract_txt(self, content_bytes: bytes) -> DocumentExtractionResult:
        text_val: str | None = None
        for enc in ("utf-8-sig", "utf-16", "latin-1"):
            try:
                text_val = content_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text_val is None or not text_val.strip():
            raise ExtractionFailedError("Plain text resume could not be decoded.")
        cleaned = text_val.replace("\r\n", "\n").strip()
        return DocumentExtractionResult(
            method=ExtractionMethod.PLAIN_TEXT,
            pages=[ExtractedPage(page_number=1, text=cleaned, ocr_used=False)],
            full_text=cleaned,
            detected_language=detect_language(cleaned),
            ocr_used=False,
            ocr_confidence=None,
            quality_score=_compute_text_quality(cleaned),
        )
