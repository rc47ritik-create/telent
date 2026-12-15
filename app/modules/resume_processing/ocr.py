"""Replaceable OCR provider interface and Tesseract CPU adapter."""

from __future__ import annotations

import asyncio
import io
import shutil
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import pytesseract
from PIL import Image, ImageOps


class OCRUnavailableError(Exception):
    """Raised when OCR is required for a scanned resume but no OCR engine is available."""


@dataclass(frozen=True, slots=True)
class OCRPageResult:
    """Per-page OCR extracted text and confidence."""

    page_number: int
    text: str
    confidence: float


@dataclass(frozen=True, slots=True)
class OCRBatchResult:
    """Aggregated OCR output across pages."""

    pages: list[OCRPageResult]
    average_confidence: float
    provider_name: str


@runtime_checkable
class OCRProvider(Protocol):
    """Abstraction allowing Tesseract CPU or external OCR engines."""

    provider_name: str

    def is_available(self) -> bool:
        """Return True if OCR engine can execute in the current environment."""
        ...

    async def extract_text_from_images(
        self, images: list[bytes], *, languages: str = "eng+hin"
    ) -> OCRBatchResult:
        """Run OCR over raw image byte payloads (PNG/JPEG/TIFF)."""
        ...


class TesseractOCRProvider:
    """Local CPU Tesseract OCR implementation using pytesseract + Pillow."""

    provider_name = "ocr_tesseract"

    def __init__(self, *, enabled: bool = True) -> None:
        self._enabled = enabled

    def is_available(self) -> bool:
        return self._enabled and shutil.which("tesseract") is not None

    async def extract_text_from_images(
        self, images: list[bytes], *, languages: str = "eng+hin"
    ) -> OCRBatchResult:
        if not self.is_available():
            raise OCRUnavailableError(
                "Tesseract OCR binary is not available on this worker host."
            )

        def _run() -> OCRBatchResult:
            page_results: list[OCRPageResult] = []
            confidences: list[float] = []
            for idx, img_bytes in enumerate(images, start=1):
                with Image.open(io.BytesIO(img_bytes)) as img:
                    gray = ImageOps.grayscale(img)
                    data = pytesseract.image_to_data(
                        gray,
                        lang=languages,
                        output_type=pytesseract.Output.DICT,
                    )
                    words: list[str] = []
                    word_confs: list[float] = []
                    for text_token, conf_raw in zip(
                        data.get("text", []),
                        data.get("conf", []),
                        strict=False,
                    ):
                        tok = str(text_token).strip()
                        if not tok:
                            continue
                        words.append(tok)
                        try:
                            c = float(conf_raw)
                            if c >= 0:
                                word_confs.append(min(1.0, max(0.0, c / 100.0)))
                        except (ValueError, TypeError):
                            pass
                    page_text = " ".join(words)
                    avg_page_conf = (
                        sum(word_confs) / len(word_confs) if word_confs else 0.0
                    )
                    confidences.append(avg_page_conf)
                    page_results.append(
                        OCRPageResult(
                            page_number=idx,
                            text=page_text,
                            confidence=round(avg_page_conf, 3),
                        )
                    )
            overall = sum(confidences) / len(confidences) if confidences else 0.0
            return OCRBatchResult(
                pages=page_results,
                average_confidence=round(overall, 3),
                provider_name=self.provider_name,
            )

        return await asyncio.to_thread(_run)


def build_ocr_provider(settings: object) -> OCRProvider:
    """Instantiate configured OCRProvider based on OCR_PROVIDER setting."""
    enabled = getattr(settings, "OCR_PROVIDER", "tesseract") != "disabled"
    return TesseractOCRProvider(enabled=enabled)

