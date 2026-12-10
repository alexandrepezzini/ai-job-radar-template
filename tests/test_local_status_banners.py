"""Offline Chromium checks for the local wizard's status and error banners."""

import os
import threading
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from unittest.mock import patch

from web_setup import SetupServer

if TYPE_CHECKING:
    from playwright.sync_api import Page

AXE_PATH = Path(__file__).parent / "vendor" / "axe-4.11.1.min.js"


@unittest.skipUnless(os.environ.get("RUN_A11Y") == "1", "requires opt-in Chromium and axe-core")
class LocalStatusBannerTests(unittest.TestCase):
    def test_banners_keep_live_regions_and_style_only_messages(self) -> None:
        from playwright.sync_api import Route, expect, sync_playwright

        summary = "Synthetic status <b>literal</b> " + "x" * 200
        error = "Synthetic error <b>literal</b> " + "x" * 200
        themes: tuple[tuple[str, Literal["light", "dark"]], ...] = (
            ("auto", "light"), ("auto", "dark"), ("light", "dark"), ("dark", "light"),
        )
        unexpected: list[str] = []
        with (
            SetupServer(("127.0.0.1", 0)) as server,
            patch("web_setup._read_saved_profile", return_value={}),
            sync_playwright() as playwright,
            playwright.chromium.launch() as browser,
        ):
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                origin = f"http://127.0.0.1:{server.server_port}"
                wizard_url = f"{origin}/?token={server.setup_token}"

                def route_fixture(replies: list[int]) -> Callable[[Route], None]:
                    def serve(route: Route) -> None:
                        if route.request.url == wizard_url and route.request.method == "GET":
                            route.continue_()
                        elif route.request.url == f"{origin}/preview-roles" and route.request.method == "POST":
                            status = 200 if not replies else 400
                            replies.append(status)
                            payload = {"roles": [], "summary": summary} if status == 200 else {"error": error}
                            route.fulfill(status=status, json=payload)
                        else:
                            unexpected.append(route.request.resource_type)
                            route.abort()
                    return serve

                for theme, os_scheme in themes:
                    with self.subTest(theme=theme, os_scheme=os_scheme), browser.new_context(
                        viewport={"width": 375, "height": 812}, color_scheme=os_scheme, service_workers="block",
                    ) as context:
                        replies: list[int] = []
                        page = context.new_page()
                        page.route("**/*", route_fixture(replies))
                        response = page.goto(wizard_url)
                        if response is None:
                            self.fail("No wizard response")
                        self.assertIn("script-src 'nonce-", response.headers["content-security-policy"])
                        page.locator("#theme-sel").select_option(theme)
                        page.evaluate(AXE_PATH.read_text(encoding="utf-8"))
                        status = page.locator("#live-msg")
                        alert = page.locator("#error-msg")
                        expect(status).to_have_role("status")
                        expect(alert).to_have_role("alert")
                        for region in (status, alert):
                            expect(region).to_have_attribute("aria-atomic", "true", timeout=1000)
                            self.assertTrue(region.evaluate(
                                "el => !el.hidden && getComputedStyle(el).display !== 'none'",
                            ))
                            self.assertEqual(region.evaluate("el => el.getBoundingClientRect().height"), 0)
                            expect(region).to_have_css("margin-block-end", "0px")

                        cv = page.locator("#cv_file")
                        cv.set_input_files({
                            "name": "fixture.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4",
                        })
                        page.locator("#btn-n2").press("Enter")
                        expect(status).to_have_text(summary)
                        expect(page.locator("#leg-2")).to_be_focused()
                        expect(alert).to_be_hidden()
                        self.assert_banner(page, "#live-msg")

                        geo = page.locator("#geo")
                        geo.clear()
                        page.locator("#btn-n3").press("Enter")
                        expect(geo).to_be_focused()
                        expect(geo).to_have_attribute("aria-invalid", "true")
                        expect(geo).to_have_attribute("aria-describedby", "h-geo error-msg")
                        expect(status).to_be_hidden()
                        english_error = alert.text_content()
                        page.locator("#lang-sel").select_option("pt-BR")
                        self.assertNotEqual(alert.text_content(), english_error)
                        geo.fill("Worldwide")
                        expect(alert).to_be_hidden()
                        expect(geo).to_have_attribute("aria-describedby", "h-geo")
                        self.assertIsNone(geo.get_attribute("aria-invalid"))

                        page.locator("#btn-p1").press("Enter")
                        page.locator("#btn-n2").press("Enter")
                        expect(alert).to_have_text(error)
                        expect(status).to_be_hidden()
                        self.assert_banner(page, "#error-msg")
                        self.assertEqual(len(replies), 2)
            finally:
                server.shutdown()
                worker.join(timeout=5)
        self.assertEqual(unexpected, [])

    def assert_banner(self, page: "Page", selector: str) -> None:
        from playwright.sync_api import expect

        region = page.locator(selector)
        expect(region).to_be_visible()
        expect(region.locator("b")).to_have_count(0)
        self.assertNotEqual(region.evaluate("el => getComputedStyle(el).backgroundColor"), "rgba(0, 0, 0, 0)")
        self.assertGreater(region.evaluate("el => parseFloat(getComputedStyle(el).borderInlineStartWidth)"), 0)
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        contrast = page.evaluate("""async selector => {
            const {passes, violations, incomplete} = await axe.run(selector, {runOnly: ['color-contrast']});
            return {passes: passes.flatMap(rule => rule.nodes.flatMap(node => node.target)),
                    violations: violations.map(rule => rule.id), incomplete: incomplete.map(rule => rule.id)};
        }""", selector)
        self.assertEqual(contrast, {"passes": [selector], "violations": [], "incomplete": []})
