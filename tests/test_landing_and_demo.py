"""Static, accessibility, auto-locale, and in-memory Demo Mode tests for the Open Source landing suite."""

from __future__ import annotations

import hashlib
import os
import unittest
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
AXE_PATH = ROOT / "tests/vendor/axe-4.11.1.min.js"
AXE_SHA256 = "7dbfabdfc6062936d79c873ddbb5f811a1219fca3928bd8cc9dd81f1e65f4720"
ALL_PAGES = ("index.html", "setup.html", "profile.html", "jobs.html", "ats-optimizer.html")
OG_IMAGE_URL = "https://hunter.p3zz1n1.com/og-image.png"
REPO_URL = "https://github.com/alexandrepezzini/ai-job-radar-template"


class LandingAndMetadataStaticTests(unittest.TestCase):
    def test_og_image_is_valid_png(self) -> None:
        image_path = DOCS / "og-image.png"
        self.assertTrue(image_path.is_file(), "Missing docs/og-image.png")
        data = image_path.read_bytes()
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"), "docs/og-image.png must be a genuine PNG")
        self.assertGreater(len(data), 10_000)

    def test_all_five_pages_share_social_metadata_csp_and_github_badge(self) -> None:
        for name in ALL_PAGES:
            with self.subTest(page=name):
                text = (DOCS / name).read_text(encoding="utf-8")
                page = BeautifulSoup(text, "html.parser")
                self.assertTrue(text.startswith("<!doctype html>"))

                # Open Graph & Twitter Card metadata
                for prop in ("og:title", "og:description", "og:type", "og:url", "og:image"):
                    tag = page.select_one(f'meta[property="{prop}"]')
                    if tag is None:
                        self.fail(f"Missing {prop} on {name}")
                    self.assertTrue(str(tag["content"]).strip(), f"Empty {prop} on {name}")
                og_img = page.select_one('meta[property="og:image"]')
                tw_card = page.select_one('meta[name="twitter:card"]')
                tw_img = page.select_one('meta[name="twitter:image"]')
                if og_img is None or tw_card is None or tw_img is None:
                    self.fail(f"Missing OG/Twitter image tags on {name}")
                self.assertEqual(og_img["content"], OG_IMAGE_URL)
                self.assertEqual(tw_card["content"], "summary_large_image")
                self.assertEqual(tw_img["content"], OG_IMAGE_URL)

                # Pack A CSP hygiene: zero inline styles/scripts, zero on* handlers
                policy = page.select_one('meta[http-equiv="Content-Security-Policy"]')
                if policy is None:
                    self.fail(f"Missing Content-Security-Policy on {name}")
                directives: dict[str, str] = {}
                for item in str(policy["content"]).split(";"):
                    parts = item.strip().split(maxsplit=1)
                    if len(parts) == 2:
                        directives[parts[0]] = parts[1]
                self.assertEqual(directives["default-src"], "'none'")
                self.assertEqual(directives["style-src"], "'self'")
                self.assertIn("'self'", directives["script-src"].split())
                self.assertEqual(page.select("style, script:not([src])"), [])
                for node in page.find_all(True):
                    self.assertFalse(any(attr.startswith("on") for attr in node.attrs))

                # Unique IDs and valid ARIA/label references
                ids = [str(node["id"]) for node in page.select("[id]")]
                self.assertEqual(len(ids), len(set(ids)), f"Duplicate IDs in {name}")
                id_set = set(ids)
                for attr in ("for", "aria-controls", "aria-labelledby", "aria-describedby"):
                    for node in page.select(f"[{attr}]"):
                        refs = set(str(node[attr]).split())
                        self.assertTrue(refs.issubset(id_set), f"Broken {attr}={refs} in {name}")

                # Open Source GitHub link in nav-shell
                gh = page.select_one("header.nav-shell a.nav-shell-github")
                if gh is None:
                    self.fail(f"Missing GitHub link in nav-shell on {name}")
                self.assertEqual(gh["href"], REPO_URL)

    def test_landing_page_eight_sections_and_ctas(self) -> None:
        page = BeautifulSoup((DOCS / "index.html").read_text(encoding="utf-8"), "html.parser")
        self.assertIsNotNone(page.select_one(".oss-badge"))
        primary = page.select_one("a#browser-wizard")
        demo = page.select_one("a#try-demo")
        if primary is None or demo is None:
            self.fail("Missing primary or demo CTA on index.html")
        self.assertEqual(primary["href"], "profile.html")
        self.assertEqual(demo["href"], "jobs.html?demo=1")
        self.assertIsNotNone(page.select_one('#privacy-status.status-banner[data-tone="info"]'))
        self.assertEqual(len(page.select(".trust-item")), 3)
        self.assertEqual(len(page.select(".module-card")), 3)
        self.assertEqual(len(page.select(".step-card")), 3)
        self.assertEqual(len(page.select(".compare-table tbody tr")), 4)
        self.assertEqual(len(page.select(".faq-list details")), 4)
        dev_setup = page.select_one('a#setup-guide-cta[href="setup.html"]')
        self.assertIsNotNone(dev_setup)


@unittest.skipUnless(os.environ.get("RUN_A11Y") == "1", "requires opt-in Chromium and axe-core")
class LandingAndDemoBrowserTests(unittest.TestCase):
    def test_landing_locales_themes_faq_and_accessibility(self) -> None:
        from playwright.sync_api import expect, sync_playwright

        from test_browser_export import ORIGIN, serve_profile

        self.assertEqual(hashlib.sha256(AXE_PATH.read_bytes()).hexdigest(), AXE_SHA256)
        axe = AXE_PATH.read_text(encoding="utf-8")
        headings = {
            "en-US": "Find matching remote jobs and tailor your resume for ATS — privately.",
            "pt-BR": "Encontre vagas remotas compatíveis e adapte seu currículo para ATS — com privacidade real.",
            "es-MX": "Encuentra vacantes remotas compatibles y adapta tu CV para ATS — con privacidad real.",
        }
        external: list[str] = []
        errors: list[str] = []
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            context = browser.new_context(
                locale="en-US", viewport={"width": 375, "height": 812}, service_workers="block",
            )
            context.route("**/*", lambda route: serve_profile(route, external))
            page = context.new_page()
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(f"{ORIGIN}/index.html")
            page.evaluate(axe)
            for width in (375, 1280):
                page.set_viewport_size({"width": width, "height": 812})
                for theme in ("light", "dark"):
                    theme_btn = page.locator("#theme")
                    for _ in range(3):
                        if theme_btn.get_attribute("data-theme-value") == theme:
                            break
                        theme_btn.click()
                    self.assertEqual(theme_btn.get_attribute("data-theme-value"), theme)
                    for locale, expected_h1 in headings.items():
                        with self.subTest(width=width, theme=theme, locale=locale):
                            page.locator("#locale").select_option(locale)
                            expect(page.locator("html")).to_have_attribute("lang", locale)
                            expect(page.locator("h1")).to_have_text(expected_h1)
                            if width == 1280:
                                header_metrics = page.evaluate("""() => {
                                    const header = document.querySelector('header.nav-shell');
                                    const brand = header.querySelector('.nav-shell-brand');
                                    const links = [...header.querySelectorAll('#primary-navigation a')];
                                    const cs = getComputedStyle(header);
                                    return {
                                        position: cs.position,
                                        height: Math.round(header.getBoundingClientRect().height),
                                        brandBg: getComputedStyle(brand).backgroundColor,
                                        decos: links.map(a => getComputedStyle(a).textDecorationLine),
                                    };
                                }""")
                                self.assertEqual(header_metrics["position"], "sticky")
                                self.assertLessEqual(abs(header_metrics["height"] - 64), 4)
                                self.assertEqual(header_metrics["brandBg"], "rgba(0, 0, 0, 0)")
                                self.assertEqual(header_metrics["decos"], ["none", "none", "none", "none"])
                            self.assertTrue(
                                page.evaluate("document.documentElement.scrollWidth <= innerWidth"),
                                f"Horizontal overflow on index.html ({width}px {theme} {locale})",
                            )
                            self.assertTrue(
                                page.locator("#browser-wizard").evaluate("n => n.getBoundingClientRect().height >= 44"),
                            )
                            self.assertTrue(
                                page.locator("#try-demo").evaluate("n => n.getBoundingClientRect().height >= 44"),
                            )
                            violations = page.evaluate("""async () => (await axe.run({runOnly: {
                                type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
                            }})).violations.map(v => [v.id, v.nodes.map(n => n.target)])""")
                            self.assertEqual(violations, [])

            # Keyboard verification on native <details> FAQ
            first_faq = page.locator(".faq-list details").first
            self.assertFalse(first_faq.evaluate("node => node.open"))
            first_faq.locator("summary").focus()
            page.keyboard.press("Enter")
            self.assertTrue(first_faq.evaluate("node => node.open"))
            page.keyboard.press("Space")
            self.assertFalse(first_faq.evaluate("node => node.open"))
        self.assertEqual(external, [])
        self.assertEqual(errors, [])

    def test_auto_locale_detection_never_writes_storage_until_manual_change(self) -> None:
        from playwright.sync_api import expect, sync_playwright

        from test_browser_export import ORIGIN, serve_profile

        external: list[str] = []
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            for browser_locale, expected_locale in (("pt-BR", "pt-BR"), ("es-MX", "es-MX"), ("fr-FR", "en-US")):
                with self.subTest(browser_locale=browser_locale):
                    context = browser.new_context(locale=browser_locale, service_workers="block")
                    context.route("**/*", lambda route: serve_profile(route, external))
                    page = context.new_page()
                    page.goto(f"{ORIGIN}/index.html")
                    expect(page.locator("html")).to_have_attribute("lang", expected_locale)
                    expect(page.locator("#locale")).to_have_value(expected_locale)
                    self.assertEqual(page.evaluate("localStorage.length"), 0)
                    context.close()

            # Manual override persists in localStorage across pages
            context = browser.new_context(locale="en-US", service_workers="block")
            context.route("**/*", lambda route: serve_profile(route, external))
            page = context.new_page()
            page.goto(f"{ORIGIN}/index.html")
            self.assertEqual(page.evaluate("localStorage.length"), 0)
            page.locator("#locale").select_option("pt-BR")
            self.assertEqual(page.evaluate("localStorage.getItem('ai_job_radar_locale')"), "pt-BR")
            page.goto(f"{ORIGIN}/jobs.html")
            expect(page.locator("html")).to_have_attribute("lang", "pt-BR")
            expect(page.locator("#language")).to_have_value("pt-BR")
            context.close()
        self.assertEqual(external, [])

    def test_demo_mode_is_in_memory_and_cleanly_exits_across_pages(self) -> None:
        from playwright.sync_api import expect, sync_playwright

        from test_browser_export import ORIGIN, serve_profile

        external: list[str] = []
        errors: list[str] = []
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            context = browser.new_context(
                locale="en-US", viewport={"width": 1280, "height": 800}, service_workers="block",
            )
            context.route("**/*", lambda route: serve_profile(route, external))
            page = context.new_page()
            page.on("pageerror", lambda err: errors.append(str(err)))

            # 1) jobs.html?demo=1 auto-loads 3 sample jobs + audit tab without localStorage mutation
            page.goto(f"{ORIGIN}/jobs.html?demo=1")
            expect(page.locator("#demo-banner")).to_be_visible()
            expect(page.locator("#job-results > li")).to_have_count(3)
            self.assertEqual(page.evaluate("localStorage.length"), 0)
            page.locator("#audit-tab").click()
            expect(page.locator("#audit-results")).to_contain_text("Greenhouse (Demo)")
            page.locator("#exit-demo").click()
            expect(page.locator("#demo-banner")).to_be_hidden()
            expect(page.locator("#job-results > li")).to_have_count(0)
            self.assertNotIn("demo=1", page.url)

            # Empty-state Try Live Demo button activates Demo Mode inline
            page.locator("#start-demo").click()
            expect(page.locator("#demo-banner")).to_be_visible()
            expect(page.locator("#job-results > li")).to_have_count(3)
            self.assertEqual(page.evaluate("localStorage.length"), 0)

            # 2) ats-optimizer.html?demo=1 pre-loads résumé & job and renders .ats-sheet
            page.goto(f"{ORIGIN}/ats-optimizer.html?demo=1")
            expect(page.locator("#demo-banner")).to_be_visible()
            expect(page.locator("#results")).to_be_visible()
            expect(page.locator(".ats-sheet")).to_be_visible()
            self.assertEqual(page.evaluate("localStorage.length"), 0)
            page.locator("#exit-demo").click()
            expect(page.locator("#demo-banner")).to_be_hidden()
            expect(page.locator("#resume-text")).to_have_value("")
            expect(page.locator("#ats-job")).to_have_value("")
            self.assertNotIn("demo=1", page.url)

            # 3) profile.html?demo=1 pre-loads synthetic profile in memory and switches to Step 2
            page.goto(f"{ORIGIN}/profile.html?demo=1")
            expect(page.locator("#demo-banner")).to_be_visible()
            expect(page.locator("#profile-step")).to_be_visible()
            expect(page.locator("#documents")).to_be_hidden()
            expect(page.locator("#titles")).to_have_value(
                "Senior Full-Stack Engineer, Staff Full-Stack Engineer, Senior Software Engineer, Product Engineer",
            )
            expect(page.locator("#min-usd")).to_have_value("120000")
            self.assertIn("linkedin.com", page.locator("#linkedin-search").get_attribute("href") or "")
            self.assertEqual(page.evaluate("localStorage.length"), 0)
            page.locator("#exit-demo").click()
            expect(page.locator("#demo-banner")).to_be_hidden()
            expect(page.locator("#documents")).to_be_visible()
            expect(page.locator("#titles")).to_have_value("")
            expect(page.locator("#min-usd")).to_have_value("")
            self.assertNotIn("demo=1", page.url)

            # Empty-state #start-demo on profile.html Step 1 enters Demo Mode and reveals Step 2
            page.locator("#start-demo").click()
            expect(page.locator("#demo-banner")).to_be_visible()
            expect(page.locator("#profile-step")).to_be_visible()
            expect(page.locator("#min-usd")).to_have_value("120000")

            # 4) ats-optimizer.html #start-demo overrides partial draft and #exit-demo resets cleanly
            page.goto(f"{ORIGIN}/ats-optimizer.html")
            page.locator("#resume-text").fill("partial draft")
            page.locator("#ats-job").fill("https://example.invalid/job")
            page.locator("#start-demo").click()
            expect(page.locator("#demo-banner")).to_be_visible()
            expect(page.locator("#results")).to_be_visible()
            self.assertIn("Orbit Works", page.locator("#resume-text").input_value())
            page.locator("#locale").select_option("pt-BR")
            expect(page.locator("#demo-banner")).to_have_attribute("aria-label", "Modo Demo")
            page.locator("#exit-demo").click()
            expect(page.locator("#demo-banner")).to_be_hidden()
            expect(page.locator("#results")).to_be_hidden()
            expect(page.locator("#job-link-help")).to_have_text("")
        self.assertEqual(external, [])
        self.assertEqual(errors, [])

    def test_nav_shell_binds_labels_by_href_even_with_stale_cached_html_order(self) -> None:
        from playwright.sync_api import Route, expect, sync_playwright

        from test_browser_export import ORIGIN, serve_profile

        legacy_nav = (
            '<nav id="primary-navigation" aria-label="Primary">'
            '<a href="index.html">Setup Guide</a>'
            '<a href="profile.html">Profile Builder</a>'
            '<a href="jobs.html" aria-current="page">Jobs &amp; Audit</a>'
            '<a href="ats-optimizer.html">ATS Optimizer</a>'
            '</nav>'
        )
        external: list[str] = []

        def serve_stale_jobs_html(route: Route) -> None:
            if route.request.url == f"{ORIGIN}/jobs.html":
                html = (DOCS / "jobs.html").read_text(encoding="utf-8")
                start = html.index('<nav id="primary-navigation"')
                end = html.index("</nav>", start) + len("</nav>")
                stale = html[:start] + legacy_nav + html[end:]
                route.fulfill(status=200, content_type="text/html", body=stale)
                return
            serve_profile(route, external)

        expected = {
            "en-US": {"jobs.html": "Jobs & Audit", "ats-optimizer.html": "ATS Optimizer",
                      "profile.html": "Profile Builder"},
            "pt-BR": {"jobs.html": "Vagas e auditoria", "ats-optimizer.html": "Otimizador ATS",
                      "profile.html": "Criador de perfil"},
            "es-MX": {"jobs.html": "Empleos y auditoría", "ats-optimizer.html": "Optimizador ATS",
                      "profile.html": "Creador de perfiles"},
        }
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            context = browser.new_context(viewport={"width": 1280, "height": 800}, service_workers="block")
            context.route("**/*", serve_stale_jobs_html)
            page = context.new_page()
            page.goto(f"{ORIGIN}/jobs.html")
            for locale, mapping in expected.items():
                page.locator("#language").select_option(locale)
                for href, label in mapping.items():
                    expect(page.locator(f'#primary-navigation a[href="{href}"]')).to_have_text(label)
        self.assertEqual(external, [])

    def test_feedback_dialog_reports_setup_page_route(self) -> None:
        from playwright.sync_api import Route, expect, sync_playwright

        from test_browser_export import ORIGIN, serve_profile

        external: list[str] = []

        def serve(route: Route) -> None:
            if route.request.url == f"{ORIGIN}/feedback-config.mjs":
                route.fulfill(
                    content_type="text/javascript",
                    body=(
                        "export const WEB3FORMS_ACCESS_KEY = '';"
                        "export const WEB3FORMS_ENDPOINT = 'https://api.web3forms.com/submit';"
                        "export const FEEDBACK_ISSUE_REPO = 'alexandrepezzini/ai-job-radar-template';"
                    ),
                )
                return
            serve_profile(route, external)

        with sync_playwright() as pw, pw.chromium.launch() as browser:
            context = browser.new_context(viewport={"width": 1280, "height": 800}, service_workers="block")
            context.route("**/*", serve)
            page = context.new_page()
            page.goto(f"{ORIGIN}/setup.html")
            page.locator(".nav-shell-feedback").click()
            issue = page.get_by_role("dialog").get_by_role("link", name="Open GitHub Issue")
            expect(issue).to_be_visible()
            href = issue.get_attribute("href") or ""
            self.assertIn("Page%3A+setup.html", href)
        self.assertEqual(external, [])


if __name__ == "__main__":
    unittest.main()
