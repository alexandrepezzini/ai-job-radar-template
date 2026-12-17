"""Opt-in Chromium tests for local, worker-only PDF text extraction."""

import base64
import os
import unittest
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import Page, Route

DOCS = Path(__file__).resolve().parents[1] / "docs"
ORIGIN = "https://pdf-test.invalid"


def synthetic_pdf(pages: list[bytes]) -> bytes:
    """Build a small PDF with Helvetica text streams and valid xref offsets."""
    kids = " ".join(f"{4 + i * 2} 0 R" for i in range(len(pages)))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    for i, contents in enumerate(pages):
        stream = b"BT /F1 1 Tf 20 100 Td (" + contents + b") Tj ET"
        objects.extend([
            (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 14400 792] "
             f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>").encode(),
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        ])
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, body in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(b"%d 0 obj\n%s\nendobj\n" % (number, body))
    start = len(pdf)
    pdf.extend(b"xref\n0 %d\n0000000000 65535 f \n" % len(offsets))
    for offset in offsets[1:]:
        pdf.extend(b"%010d 00000 n \n" % offset)
    pdf.extend(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(offsets), start))
    return bytes(pdf)


@unittest.skipUnless(os.environ.get("RUN_BROWSER_PDF") == "1", "requires opt-in Chromium")
class BrowserPdfTests(unittest.TestCase):
    def setUp(self) -> None:
        from playwright.sync_api import sync_playwright

        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        context = browser.new_context(service_workers="block")
        self.addCleanup(context.close)
        self.page: Page = context.new_page()
        self.requests: list[str] = []
        self.worker_replacement: str | None = None
        self.allowed_urls = {
            f"{ORIGIN}/", f"{ORIGIN}/pdf-extract.mjs", f"{ORIGIN}/pdf-extract-worker.mjs",
            f"{ORIGIN}/vendor/pdfjs-6.5.438/pdf.min.mjs", f"{ORIGIN}/vendor/pdfjs-6.5.438/pdf.worker.min.mjs",
        }
        context.route("**/*", self._route)
        self.page.goto(ORIGIN)
        self.addCleanup(self._assert_allowed_requests)

    def _assert_allowed_requests(self) -> None:
        self.assertEqual(set(self.requests) - self.allowed_urls, set())

    def _route(self, route: "Route") -> None:
        url = route.request.url
        self.requests.append(url)
        csp = {"Content-Security-Policy": "default-src 'none'; script-src 'self'; worker-src 'self'"}
        if url == f"{ORIGIN}/":
            route.fulfill(content_type="text/html", body="<!doctype html><title>PDF extraction test</title>",
                          headers=csp)
        elif url == f"{ORIGIN}/pdf-extract-worker.mjs" and self.worker_replacement is not None:
            route.fulfill(content_type="text/javascript", body=self.worker_replacement, headers=csp)
        elif url in self.allowed_urls and (path := DOCS / url.removeprefix(f"{ORIGIN}/")).is_file():
            route.fulfill(content_type="text/javascript", path=path, headers=csp)
        else:
            route.abort()

    def extract(self, pdf: bytes, pages: int) -> str:
        result = self.page.evaluate(
            """async ([encoded, pages]) => {
                const { extractPdf } = await import('/pdf-extract.mjs');
                const data = Uint8Array.from(atob(encoded), c => c.charCodeAt(0)).buffer;
                try { return await extractPdf(data, pages); }
                catch (error) { return `error:${error.message}`; }
            }""",
            [base64.b64encode(pdf).decode(), pages],
        )
        self.assertIsInstance(result, str)
        return str(result)

    def test_extracts_only_requested_pages_and_makes_no_external_requests(self) -> None:
        pdf = synthetic_pdf([f"Synthetic page {i:02}".encode() for i in range(1, 42)])
        for limit in (15, 40):
            with self.subTest(limit=limit):
                self.assertEqual(self.extract(pdf, limit), "error:pdf-too-many-pages")
                allowed = synthetic_pdf([f"Synthetic page {i:02}".encode() for i in range(1, limit + 1)])
                self.assertEqual(self.extract(allowed, limit).splitlines(), [
                    f"Synthetic page {i:02}" for i in range(1, limit + 1)
                ])

    def test_strips_standalone_pagination_lines_from_pdf(self) -> None:
        pdf = synthetic_pdf([b"Experience", b"Page 1 of 3", b"Page 2 of 3", b"Used Python"])
        self.assertEqual(self.extract(pdf, 15).splitlines(), ["Experience", "Used Python"])

    def test_rejects_bad_inputs_before_starting_a_worker(self) -> None:
        self.assertEqual(self.extract(b"not a PDF", 15), "error:invalid-pdf")
        exact = synthetic_pdf([b"Synthetic at capacity"]).ljust(5 * 1024 * 1024, b" ")
        self.assertEqual(self.extract(exact + b" ", 15), "error:pdf-too-large")
        self.assertEqual(self.extract(exact, 41), "error:invalid-page-limit")
        self.assertNotIn(f"{ORIGIN}/pdf-extract-worker.mjs", self.requests)
        self.assertEqual(self.extract(exact, 15), "Synthetic at capacity")

    def test_malformed_pdf_has_a_stable_error_and_blank_pdf_returns_empty_text(self) -> None:
        self.assertEqual(self.extract(b"%PDF-1.7\nthis is not a valid PDF", 15), "error:pdf-extraction-failed")
        self.assertEqual(self.extract(synthetic_pdf([b""]), 15), "")

    def test_password_protected_pdf_fails_without_prompting(self) -> None:
        from pypdf import PdfWriter

        raw = BytesIO(synthetic_pdf([b"Synthetic protected text"]))
        writer = PdfWriter(clone_from=raw)
        writer.encrypt("synthetic fixture")
        output = BytesIO()
        writer.write(output)
        self.assertEqual(self.extract(output.getvalue(), 15), "error:pdf-extraction-failed")

    def test_caps_extracted_utf8_bytes(self) -> None:
        pdf = synthetic_pdf([b"\\351" * 14000] * 25)
        self.assertEqual(self.extract(pdf, 40), "error:pdf-text-too-large")

    def test_deadline_terminates_a_nonresponsive_worker(self) -> None:
        self.worker_replacement = "self.onmessage = () => { while (true) {} };"
        self.page.evaluate("""() => {
            const terminate = Worker.prototype.terminate;
            window.terminations = 0;
            Worker.prototype.terminate = function () {
                window.terminations++;
                return terminate.call(this);
            };
        }""")
        self.page.clock.install()
        self.page.clock.pause_at(self.page.evaluate("Date.now()") + 100)
        self.page.evaluate("""async () => {
            const { extractPdf } = await import('/pdf-extract.mjs');
            window.failure = '';
            extractPdf(new TextEncoder().encode('%PDF-1.4').buffer, 15).catch(error => {
                window.failure = error.message;
            });
        }""")
        self.page.clock.run_for(9999)
        self.assertEqual(self.page.evaluate("window.terminations"), 0)
        self.page.clock.run_for(1)
        self.assertEqual(self.page.evaluate("window.terminations"), 1)
        self.assertEqual(self.page.evaluate("window.failure"), "pdf-timeout")
