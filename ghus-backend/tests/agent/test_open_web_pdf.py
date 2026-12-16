"""Monitor reads PDFs through the platform's shared page reader (16 Dec 2026).

Before, a PDF reached the page scorer and the Light Pull as its raw bytes decoded as
text. Now its text layer is read; an unreadable one comes back empty with its reason,
never as an error (an error would put the whole site on the refused list for a day)."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

from agents.discovery.search.phase2 import OpenWebEventSource

_FIXTURE = Path(__file__).resolve().parents[3] / "tests" / "pdf_fixture.py"
_spec = importlib.util.spec_from_file_location("platform_pdf_fixture", _FIXTURE)
fixture = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fixture)


class FakeHttp:
    def __init__(self, body: bytes, content_type: str):
        self.body, self.content_type = body, content_type

    def get(self, url):
        return SimpleNamespace(url=url, status_code=200, content=self.body,
                               text=self.body.decode("latin-1"),
                               headers={"content-type": self.content_type})


def _fetch(body, content_type):
    return OpenWebEventSource({}, http=FakeHttp(body, content_type)).fetch(
        "https://www.azwater.gov/report.pdf")


def test_a_pdf_is_read_as_its_text():
    doc = _fetch(fixture.make_pdf(fixture.REPORT), "application/pdf")
    assert "lining canals and scheduling deliveries" in doc.content
    assert "%PDF" not in doc.content and "endobj" not in doc.content
    assert doc.content_type == "text/plain"
    assert doc.meta["format"] == "pdf" and doc.meta["truncated"] is False


def test_an_unreadable_pdf_is_empty_with_its_reason_not_an_error():
    doc = _fetch(b"%PDF-1.4\nbroken", "application/octet-stream")
    assert doc.content == ""
    assert doc.meta["unreadable"] == "PDF could not be read"


def test_web_pages_and_other_downloads_are_unchanged():
    page = _fetch(b"<html><p>Water council</p></html>", "text/html; charset=utf-8")
    assert page.content == "<html><p>Water council</p></html>"
    assert page.content_type.startswith("text/html") and "format" not in page.meta
    other = _fetch(b"PK\x03\x04zip", "application/octet-stream")
    assert other.content.startswith("PK") and "format" not in other.meta
