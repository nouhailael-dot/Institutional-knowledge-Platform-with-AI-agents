"""The shared page reader (page_reader/, 16 Dec 2026): what a fetched file says, as text,
for Explore and Map and for Monitor alike."""
import io
import unittest

from pdf_fixture import REPORT, make_pdf
from page_reader import MAX_PDF_CHARS, Unreadable, is_pdf, might_be_pdf, pdf_text


class PageReaderTests(unittest.TestCase):
    def test_a_pdf_is_known_by_its_own_start_not_its_label(self):
        pdf = make_pdf(REPORT)
        self.assertTrue(is_pdf("application/pdf", pdf))
        self.assertTrue(is_pdf("application/octet-stream", pdf))         # a generic download
        self.assertFalse(is_pdf("application/octet-stream", b"PK\x03\x04"))
        self.assertFalse(is_pdf("text/html", pdf))                       # a web page is not checked
        self.assertFalse(might_be_pdf("image/png"))

    def test_its_text_layer_is_read(self):
        text, truncated = pdf_text(make_pdf(REPORT))
        self.assertIn("lining canals and scheduling deliveries", text)
        self.assertFalse(truncated)

    def test_what_cannot_be_read_says_why(self):
        for data, why in ((make_pdf("Cover"), "no readable text"),
                          (b"%PDF-1.4\nbroken", "could not be read"),
                          (b"%PDF-" + b"0" * 8_000_001, "larger than 8 MB")):
            with self.subTest(why=why), self.assertRaisesRegex(Unreadable, why):
                pdf_text(data)
        self.assertTrue(issubclass(Unreadable, ValueError))   # callers treat it as a page error

    def test_a_long_pdf_stops_at_its_limits(self):
        from pypdf import PdfReader, PdfWriter
        page = PdfReader(io.BytesIO(make_pdf(REPORT))).pages[0]
        writer, out = PdfWriter(), io.BytesIO()
        for _ in range(60):
            writer.add_page(page)
        writer.write(out)
        text, truncated = pdf_text(out.getvalue())
        self.assertTrue(truncated)
        self.assertLessEqual(len(text), MAX_PDF_CHARS)


if __name__ == "__main__":
    unittest.main()


class HtmlReaderTests(unittest.TestCase):
    """One HTML reader for both pages (page_reader.html, 16 Dec 2026)."""
    PAGE = ("<html><head><title>Example Water Council</title>"
            "<meta name='description' content='A council of Arizona irrigation districts.'>"
            "<script type='application/ld+json'>{\"@type\": \"Event\", \"name\": \"Field Day\"}</script>"
            "</head><body><nav>Home | About | Donate</nav><main><p>We represent 12 districts.</p>"
            "<a href='/register'>Register for Field Day</a></main>"
            "<footer>Example Water Council, 1 Main St, Phoenix, AZ</footer><script>track()</script></body></html>")

    def test_the_page_as_both_pages_read_it(self):
        from page_reader.html import reading_text
        text = reading_text(self.PAGE)
        self.assertTrue(text.startswith("Example Water Council\nA council of Arizona irrigation districts."))
        self.assertIn("We represent 12 districts.", text)
        self.assertIn("Structured data:", text)
        self.assertIn("Register for Field Day: /register", text)
        self.assertIn("Footer: Example Water Council, 1 Main St, Phoenix, AZ", text)
        self.assertNotIn("Donate", text)                  # navigation left out
        self.assertNotIn("track()", text)                 # scripts never read

    def test_monitor_reads_the_same_text(self):
        import sys
        from pathlib import Path
        sys.path.append(str(Path(__file__).resolve().parents[1] / "ghus-backend"))
        try:
            from agents.discovery.page_facts import page_text
        except ImportError:                               # the backend's packages are not here
            self.skipTest("ghus-backend dependencies not installed in this environment")
        from page_reader.html import reading_text
        self.assertEqual(page_text(self.PAGE), reading_text(self.PAGE, 16000))
