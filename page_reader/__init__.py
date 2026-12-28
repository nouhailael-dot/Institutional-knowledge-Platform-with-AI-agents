"""What a fetched page says, as text - one reader for Explore and Map and for Monitor
(16 Dec 2026).

Both pages fetch pages their own way (the map through a pinned connection, Monitor
through its robots-aware client), then hand the bytes here. Only what a file *says*
is decided here, so a fix to it - PDFs first - reaches both pages at once.

    from page_reader import is_pdf, pdf_text, Unreadable

Like ``writer/``, it lives at the repository root: the platform imports it directly, and
ghus-backend reaches it by putting the repository root last on its path (its own
``src`` package must keep winning).
"""
from __future__ import annotations

import io
import logging

# A PDF's first pages are mostly its cover and contents, so more of it is kept than of a
# web page, for the reader's excerpt to choose from.
MAX_PDF_BYTES = 8_000_000
MAX_PDF_PAGES = 40
MAX_PDF_CHARS = 60_000
MIN_PDF_CHARS = 200            # less than this is a scanned (image-only) file
PDF_TYPES = ("application/pdf", "application/x-pdf")
GENERIC_TYPES = ("application/octet-stream", "binary/octet-stream", "application/download")


class Unreadable(ValueError):
    """A file that cannot be read as text; the caller keeps its search snippet instead."""


def might_be_pdf(content_type: str | None) -> bool:
    """A PDF's type, or a generic download that may turn out to be one."""
    mime = str(content_type or "").lower()
    return any(t in mime for t in PDF_TYPES + GENERIC_TYPES)


def is_pdf(content_type: str | None, data: bytes) -> bool:
    """True when the bytes are a PDF: the file's own start decides, not its label."""
    return might_be_pdf(content_type) and bytes(data[:1024]).lstrip().startswith(b"%PDF-")


def pdf_text(data: bytes) -> tuple[str, bool]:
    """(text, truncated) of a PDF's text layer: at most MAX_PDF_PAGES pages and
    MAX_PDF_CHARS characters. A protected, broken, scanned or too-large PDF raises
    Unreadable, so it is treated like any page that could not be read."""
    if len(data) > MAX_PDF_BYTES:
        raise Unreadable("PDF larger than 8 MB skipped")
    try:
        from pypdf import PdfReader
    except ImportError as exc:                       # an environment without it
        raise Unreadable("PDF reader not installed") from exc
    logging.getLogger("pypdf").setLevel(logging.ERROR)   # its repair notes are not errors
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise Unreadable("Protected PDF skipped")
        parts, size, pages = [], 0, len(reader.pages)
        for page in reader.pages[:MAX_PDF_PAGES]:
            piece = " ".join((page.extract_text() or "").split())
            if piece:
                parts.append(piece)
                size += len(piece) + 2
            if size >= MAX_PDF_CHARS:
                break
    except Unreadable:
        raise
    except Exception as exc:  # noqa: BLE001 - a broken file is a gap, never a crash
        raise Unreadable("PDF could not be read") from exc
    text = "\n\n".join(parts)
    if len(text) < MIN_PDF_CHARS:
        raise Unreadable("PDF has no readable text (scanned or image only)")
    return text[:MAX_PDF_CHARS], pages > MAX_PDF_PAGES or len(text) > MAX_PDF_CHARS
