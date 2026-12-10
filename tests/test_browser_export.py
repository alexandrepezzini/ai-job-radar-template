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
        for control in ("download-profile", "download-resume", "publish", "save-secrets", "run-first-scan"):
            self.assertIsNotNone(page.select_one(f"#{control}[disabled]"))
        token_field = page.select_one('#github-token[type="password"]')
        if token_field is None:
            self.fail("Missing GitHub password field")
        self.assertEqual(token_field.get("autocomplete"), "off")
        self.assertIsNotNone(page.select_one('#publish-consent[type="checkbox"]'))
        self.assertIsNotNone(page.select_one('#publish[disabled]'))
        self.assertFalse(any(key.startswith("on") for node in page.find_all(True) for key in node.attrs))
        policy = page.select_one('meta[http-equiv="Content-Security-Policy"]')
        self.assertIn("connect-src https://api.github.com;", str(policy))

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
                page.locator("#publication summary").click()
                calls: list[str] = []
                repo_url = "https://api.github.com/repos/example-user/private-radar"
                head, tree, new_tree, commit = (letter * 40 for letter in "abcd")
                current = head
                private = False

                def github(route: Route) -> None:
                    nonlocal current
                    req = route.request
                    calls.append(req.method)
                    path = req.url.removeprefix(repo_url)
                    ref = {"ref": "refs/heads/main", "object": {"type": "commit", "sha": current}}
                    if path == "":
                        route.fulfill(json={"private": private, "visibility": "private" if private else "public",
                                            "default_branch": "main", "id": 123,
                                            "full_name": "example-user/private-radar"})
                    elif path == "/git/ref/heads/main":
                        route.fulfill(json=ref)
                    elif path == f"/git/commits/{head}":
                        route.fulfill(json={"sha": head, "tree": {"sha": tree}})
                    elif path == "/git/trees":
                        payload = req.post_data_json
                        if not isinstance(payload, dict):
                            self.fail("Expected a JSON object in tree creation request")
                        entries = payload["tree"]
                        self.assertEqual([entry["path"] for entry in entries],
                                         ["user_profile.json", "sanitized_resume.md"])
                        self.assertEqual(json.loads(entries[0]["content"])["experience_years"], {"jira": 3})
                        self.assertEqual(entries[1]["content"].strip(), text.strip())
                        route.fulfill(status=201, json={"sha": new_tree})
                    elif path == "/git/commits":
                        self.assertEqual(req.post_data_json, {
                            "message": "Publish Job Radar profile", "tree": new_tree, "parents": [head],
                        })
                        route.fulfill(status=201, json={"sha": commit})
                    elif path == "/git/refs/heads/main":
                        self.assertEqual(req.post_data_json, {"sha": commit, "force": False})
                        current = commit
                        ref["object"] = {"type": "commit", "sha": current}
                        route.fulfill(json=ref)
                    else:
                        route.abort()

                context.route(f"{repo_url}**", github)
                page.locator("#github-repo").fill("AlexandrePezzini/AI-Job-Radar-Template")
                page.locator("#github-token").fill("synthetic-credential")
                page.locator("#verify-repo").click()
                expect(page.locator("#publication-status")).to_contain_text("public template is not allowed")
                self.assertEqual(calls, [])
                expect(page.locator("#github-token")).to_have_value("")
                page.locator("#github-repo").fill("example-user/private-radar")
                page.locator("#github-token").fill("synthetic-credential")
                page.locator("#verify-repo").click()
                expect(page.locator("#publication-status")).to_contain_text("Publication is blocked")
                expect(page.locator("#publish")).to_be_disabled()
                expect(page.locator("#github-token")).to_have_value("")
                self.assertEqual(calls, ["GET"])
                private = True
                page.locator("#github-token").fill("synthetic-credential")
                page.locator("#verify-repo").click()
                expect(page.locator("#verified-destination")).to_contain_text("example-user/private-radar (main)")
                expect(page.locator("#publish")).to_be_disabled()
                page.locator("#publish-consent").check()
                self.assertEqual(calls, ["GET", "GET"])
                page.locator("#github-token").fill("synthetic-credential")
                page.locator("#publish").click()
                expect(page.locator("#publication-status")).to_contain_text("published in one commit")
                expect(page.locator("#github-token")).to_have_value("")
                self.assertEqual([method for method in calls if method != "GET"], ["POST", "POST", "PATCH"])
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
