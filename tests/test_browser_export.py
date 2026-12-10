import json
import os
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit

from bs4 import BeautifulSoup

from test_browser_pdf import synthetic_pdf

DOCS = Path(__file__).resolve().parents[1] / "docs"
ORIGIN = "https://export-test.invalid"


class BrowserExportTests(unittest.TestCase):
    def test_page_contract(self) -> None:
        page = BeautifulSoup((DOCS / "profile.html").read_text(), "html.parser")
        ids = [node.get("id") for node in page.select("[id]")]
        self.assertEqual(len(ids), len(set(ids)))
        for node in page.select("label[for]"):
            self.assertIn(node.get("for"), ids)
        self.assertEqual(len(page.select("main")), 1)
        self.assertEqual(len(page.select("[role=status]")), 1)
        self.assertEqual(len(page.select("[disabled]")), 2)
        self.assertFalse(any(key.startswith("on") for node in page.find_all(True) for key in node.attrs))
        self.assertIn("connect-src 'none'", str(page.select_one('meta[http-equiv="Content-Security-Policy"]')))

    @unittest.skipUnless(os.environ.get("RUN_A11Y") == "1", "requires opt-in Chromium and axe-core")
    def test_local_pdf_review_and_export(self) -> None:
        from playwright.sync_api import Route, sync_playwright

        external: list[str] = []

        def serve(route: Route) -> None:
            url = route.request.url
            path = DOCS / unquote(urlsplit(url).path).lstrip("/")
            if not url.startswith(ORIGIN + "/") or not path.resolve().is_relative_to(DOCS) or not path.is_file():
                external.append(url)
                route.abort()
                return
            kinds = {".mjs": "text/javascript", ".css": "text/css", ".html": "text/html"}
            route.fulfill(path=path, content_type=kinds[path.suffix])

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                context = browser.new_context(viewport={"width": 375, "height": 900}, service_workers="block")
                context.route("**/*", serve)
                page = context.new_page()
                page.goto(f"{ORIGIN}/profile.html")
                page.locator("#resume").set_input_files({
                    "name": "fixture.pdf", "mimeType": "application/pdf",
                    "buffer": synthetic_pdf([b"Support Engineer | sample@example.test"]),
                })
                page.locator("#growth").set_input_files({
                    "name": "growth.md", "mimeType": "text/markdown", "buffer": b"Improved runbooks.",
                })
                page.locator("#extract").click()
                from playwright.sync_api import expect

                expect(page.locator("#status")).to_have_text("Text is ready to review.")
                text = page.locator("#review").input_value()
                self.assertIn("Support Engineer", text)
                self.assertNotIn("sample@example.test", text)
                page.locator("#titles").fill("Support Engineer")
                page.locator("#skills").fill("Jira=3")
                self.assertTrue(page.locator("#download-profile").is_disabled())
                page.locator("#confirmed").check()
                with page.expect_download() as downloaded:
                    page.locator("#download-profile").click()
                self.assertEqual(downloaded.value.suggested_filename, "user_profile.json")
                data = json.loads(downloaded.value.path().read_text())
                self.assertEqual(data["experience_years"], {"jira": 3})
                self.assertFalse(data["gemini_opt_in"])
                with page.expect_download() as downloaded_resume:
                    page.locator("#download-resume").click()
                self.assertEqual(downloaded_resume.value.suggested_filename, "sanitized_resume.md")
                self.assertEqual(downloaded_resume.value.path().read_text().strip(), text.strip())
                page.locator("#review").fill("Updated text")
                self.assertTrue(page.locator("#download-profile").is_disabled())
                page.evaluate((DOCS.parent / "tests/vendor/axe-4.11.1.min.js").read_text())
                for locale in ("en-US", "pt-BR", "es-MX"):
                    page.locator("#locale").select_option(locale)
                    self.assertEqual(page.locator("html").get_attribute("lang"), locale)
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                    self.assertEqual(page.evaluate("""async () => (await axe.run()).violations
                        .filter(item => ['serious','critical'].includes(item.impact)).map(item => item.id)"""), [])
                self.assertEqual(external, [])
            finally:
                browser.close()
