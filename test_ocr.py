"""
Tests for ocr.py — the scanned-PDF fallback.

Skipped automatically when Tesseract/poppler aren't installed (a system
dependency, not a pip package) or when the real fixture files aren't present
(Statements/ is gitignored — personal financial documents, not shipped with
the repo). CI or a fresh clone should skip cleanly rather than fail.
"""

import paths
import shutil
from pathlib import Path

import pytest

import ocr

HAS_TESSERACT = shutil.which("tesseract") is not None and shutil.which("pdftoppm") is not None
SCANNED_PDF = paths.STATEMENTS_DIR / "UWCU" / "UWCU May 2026.pdf"
NATIVE_PDF  = paths.STATEMENTS_DIR / "UWCU" / "UWCU Apr 2026.pdf.pdf"

needs_ocr = pytest.mark.skipif(not HAS_TESSERACT, reason="tesseract/poppler not installed")
needs_scanned_fixture = pytest.mark.skipif(not SCANNED_PDF.exists(), reason="fixture not present (gitignored)")
needs_native_fixture = pytest.mark.skipif(not NATIVE_PDF.exists(), reason="fixture not present (gitignored)")


@needs_scanned_fixture
def test_scanned_pdf_is_detected():
    assert ocr.is_scanned(SCANNED_PDF.read_bytes())[0] is True


@needs_native_fixture
def test_native_pdf_is_not_flagged_as_scanned():
    """A real text-layer PDF must not take the (slow, less reliable) OCR path."""
    assert ocr.is_scanned(NATIVE_PDF.read_bytes())[0] is False


def test_empty_bytes_are_not_scanned():
    """A corrupt/non-PDF upload shouldn't be misdiagnosed as 'go OCR this'."""
    assert ocr.is_scanned(b"")[0] is False


@needs_ocr
@needs_scanned_fixture
def test_extract_text_recovers_real_content():
    text = ocr.extract_text(SCANNED_PDF.read_bytes())
    # Known-present, distinctive strings from the actual statement.
    assert "REWARDS CHECKING" in text
    assert "PINKUS MARKET" in text
