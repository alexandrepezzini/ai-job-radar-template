import hashlib
import os
import re
import unittest
from base64 import b64encode
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup

import core_setup

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/index.html"


class OnboardingPageTests(unittest.TestCase):
    def test_pages_custom_domain_and_public_links(self) -> None:
        hostname = "hunter.p3zz1n1.com"
        self.assertEqual((PAGE.parent / "CNAME").read_bytes(), f"{hostname}\n".encode())
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"[interactive setup guide](https://{hostname}/)", readme)
        self.assertIn(f"[browser profile builder](https://{hostname}/profile.html)", readme)

    def test_static_contract(self) -> None:
        text = PAGE.read_text(encoding="utf-8")
        page = BeautifulSoup(text, "html.parser")
        self.assertTrue(text.startswith("<!doctype html>"))
        self.assertEqual(len(page.select("main")), 1)
        ids = [node.get("id") for node in page.select("[id]")]
        self.assertEqual(len(ids), len(set(ids)))
        for attribute in ("for", "aria-controls", "aria-labelledby", "aria-describedby"):
            for node in page.select(f"[{attribute}]"):
                self.assertTrue(set(str(node[attribute]).split()).issubset(ids))
        self.assertEqual(len(page.select('[role="tab"]')), 3)
        self.assertEqual(len(page.select('[aria-live="polite"]')), 1)
        self.assertEqual({str(node["value"]) for node in page.select("#locale option")}, {"en-US", "pt-BR", "es-MX"})
        self.assertIsNone(page.find(re.compile(r"^(iframe|img|form)$")))
        self.assertEqual([(node.get("rel"), node.get("href")) for node in page.select("link")], [(["icon"], "data:,")])
        for node in page.find_all(True):
            self.assertFalse(any(attr.startswith("on") or attr == "src" for attr in node.attrs))
        policy = str(page.select_one('meta[http-equiv="Content-Security-Policy"]'))
        for asset in page.select("style, script"):
            digest = b64encode(hashlib.sha256(asset.get_text().encode()).digest()).decode()
            self.assertIn(f"sha256-{digest}", policy)
        self.assertIn("connect-src 'none'", policy)

    def test_local_destination_never_falls_back_when_explicit_value_is_invalid(self) -> None:
        for value, expected in (
            ("account-1/private-copy", "account-1/private-copy"), ("", ""),
            (core_setup.TEMPLATE_REPO, ""), (core_setup.TEMPLATE_REPO.upper(), ""),
            ("account/..", ""), ("bad/name;command", ""), ("https://github.com/account/repo", ""),
        ):
            with self.subTest(value=value), patch.dict(os.environ, {"AI_JOB_RADAR_SETUP_REPO": value}):
                with patch.object(core_setup.subprocess, "check_output") as git:
                    self.assertEqual(core_setup.get_github_repo(), expected)
                    git.assert_not_called()

    def test_explicit_target_must_be_verified_private_before_publication(self) -> None:
        repo = "fictional-owner/private-radar"
        with (
            patch.dict(os.environ, {"AI_JOB_RADAR_SETUP_REPO": repo}, clear=True),
            patch.object(core_setup.requests.Session, "get") as get,
        ):
            get.return_value.status_code = 200
            metadata = {"full_name": repo, "default_branch": "main"}
            get.return_value.json.return_value = {**metadata, "private": False}
            self.assertIsNone(core_setup.get_private_publication_target("github_pat_fixture"))
            get.return_value.json.return_value = {**metadata, "private": True}
            self.assertEqual(core_setup.get_private_publication_target("github_pat_fixture"), (repo, "main"))

    @unittest.skipUnless(os.environ.get("RUN_A11Y") == "1", "requires opt-in Chromium and axe-core")
    def test_browser_locales_commands_and_keyboard(self) -> None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 375, "height": 812}, service_workers="block")
                page.route("http**://**", lambda route: route.abort())
                external: list[str] = []
                page.on(
                    "request", lambda request: external.append(request.url) if request.url.startswith("http") else None,
                )
                page.add_init_script("""Object.defineProperty(navigator, 'clipboard', {
                    value: {writeText: async text => { window.copiedCommand = text; }}
                });""")
                page.goto(PAGE.as_uri())
                axe = ROOT / "tests/vendor/axe-4.11.1.min.js"
                self.assertEqual(hashlib.sha256(axe.read_bytes()).hexdigest(),
                                 "7dbfabdfc6062936d79c873ddbb5f811a1219fca3928bd8cc9dd81f1e65f4720")
                page.evaluate(axe.read_text(encoding="utf-8"))
                page.locator("#windows").focus()
                page.keyboard.press("ArrowRight")
                self.assertEqual(page.locator("[role=tab][aria-selected=true]").get_attribute("id"), "macos")
                page.locator("#owner").fill("example-user")
                page.locator("#repo").fill("private-radar")
                for os_id, tools in (
                    ("windows", ("Invoke-WebRequest", "Expand-Archive", "winget")),
                    ("macos", ("curl", "unzip", "python3.12")), ("linux", ("curl", "unzip", "python3.12")),
                ):
                    page.locator(f"#{os_id}").click()
                    command = page.locator("#command").inner_text()
                    self.assertNotIn("\n", command)
                    for token in (*tools, "example-user/private-radar", "--require-hashes", "web_setup.py"):
                        self.assertIn(token, command)
                for locale in ("en-US", "pt-BR", "es-MX"):
                    page.locator("#locale").select_option(locale)
                    self.assertEqual(page.locator("html").get_attribute("lang"), locale)
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                    self.assertEqual(page.evaluate("""async () => (await axe.run()).violations
                        .filter(item => ['serious','critical'].includes(item.impact)).map(item => item.id)"""), [])
                page.locator("#copy").click()
                self.assertEqual(page.evaluate("window.copiedCommand"), page.locator("#command").inner_text())
                self.assertTrue(page.locator("#status").inner_text())
                self.assertEqual(external, [])
                page.locator("#owner").fill("AlexandrePezzini")
                page.locator("#repo").fill("AI-Job-Radar-Template")
                self.assertTrue(page.locator("#copy").is_disabled())
                self.assertEqual(page.locator("#command").inner_text(), "")
                self.assertIn("copia privada", page.locator('[data-t="cloudMode"]').inner_text())
                builder = page.locator('[data-t="browserProfile"]')
                self.assertEqual(builder.get_attribute("href"), "profile.html")
                self.assertIn("sin instalación", builder.inner_text())
                page.locator("#repo").fill("bad; command")
                self.assertNotIn("bad; command", page.locator("#command").inner_text())
                self.assertTrue(page.locator("#copy").is_disabled())
            finally:
                browser.close()
