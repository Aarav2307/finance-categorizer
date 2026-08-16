"""
OCR fallback for scanned (image-only) statement PDFs.

Every parser in this app reads pdfplumber's text layer. That's fine for a
native, "print to PDF"-style statement — but a statement that was scanned
(or exported as flattened images, which some banks do) has no text layer at
all: pdfplumber reports zero characters on every page, and the existing
pipeline silently returns no transactions.

This module detects that case and produces text via Tesseract OCR instead, so
the *existing*, already-validated line parsers in main.py can run on it
unchanged. It does not parse anything itself.

Requires the `tesseract` binary and `poppler` (for pdf2image) on the system —
`brew install tesseract poppler` on macOS. Both are OCR/rasterization engines,
not Python packages, so they can't be pulled in via pip.
"""

import io

import pdfplumber

# A genuinely blank/corrupt PDF and a scanned one look the same to pdfplumber
# (zero chars) — but a scan carries a full-page image while a truly empty PDF
# doesn't. Requiring both avoids OCR'ing something that has no chance of
# containing a statement.
_TEXT_THRESHOLD = 20


def is_scanned(content: bytes) -> tuple[bool, int]:
    """
    (True, page_count) if `content` looks like an image-only PDF: essentially
    no extractable text, but at least one embedded image per page.

    Bytes that aren't a valid PDF at all return (False, 0) rather than
    raising — that's a different failure (nothing to open), not "go OCR this",
    and the caller already has its own error path for an unreadable upload.
    """
    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            pages = pdf.pages
            total_chars = sum(len(p.chars) for p in pages)
            has_images = all(len(p.images) >= 1 for p in pages) if pages else False
            return (total_chars < _TEXT_THRESHOLD and has_images and len(pages) > 0), len(pages)
    except Exception:
        return False, 0


def extract_text(content: bytes, dpi: int = 300) -> str:
    """
    Rasterize every page and OCR it, returning the pages joined the same way
    pdfplumber's own page.extract_text() output is joined elsewhere in this
    codebase — so downstream regexes see the same shape either way.

    300 DPI is Tesseract's own recommended floor for small print (a statement's
    transaction rows are ~8-9pt type); going lower measurably drops accuracy,
    going much higher mostly costs time without a corresponding gain.
    """
    import pdf2image
    import pytesseract

    pages = pdf2image.convert_from_bytes(content, dpi=dpi)
    return '\n'.join(pytesseract.image_to_string(page) for page in pages)
