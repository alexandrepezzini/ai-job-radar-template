"""Opt-in Chromium and axe-core checks for all wizard steps and locales."""

import hashlib
import json
import os
import re
import threading
import unittest
from pathlib import Path
from typing import Literal
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

from web_setup import SetupServer

AXE_PATH = Path(__file__).parent / "vendor" / "axe-4.11.1.min.js"


NAV_PAGES = ("index.html", "profile.html", "jobs.html", "ats-optimizer.html", "setup.html")
NAV_LINKS = ("profile.html", "jobs.html", "ats-optimizer.html", "setup.html")
NAV_COPY = {
    "en-US": ("Primary", "Menu", "Language", "Theme",
              ["Profile Builder", "Jobs & Audit", "ATS Optimizer", "Setup Guide"]),
    "pt-BR": ("Principal", "Menu", "Idioma", "Tema",
              ["Criador de perfil", "Vagas e auditoria", "Otimizador ATS", "Guia de instalação"]),
    "es-MX": ("Principal", "Menú", "Idioma", "Tema",
              ["Creador de perfiles", "Empleos y auditoría", "Optimizador ATS", "Guía de instalación"]),
}


class NavigationMarkupTests(unittest.TestCase):
    def test_shared_svg_favicon_and_same_origin_image_policy(self) -> None:
        from bs4 import BeautifulSoup

        docs = Path(__file__).resolve().parents[1] / "docs"
        for name in NAV_PAGES:
            with self.subTest(page=name):
                page = BeautifulSoup((docs / name).read_text(), "html.parser")
                self.assertEqual([(icon.get("href"), icon.get("type")) for icon in page.select("link[rel=icon]")],
                                 [("favicon.svg", "image/svg+xml")])
                policy = page.select_one('meta[http-equiv="Content-Security-Policy"]')
                if policy is None:
                    self.fail("Missing Content-Security-Policy")
                self.assertIn("img-src 'self'", str(policy["content"]).split("; "))
        favicon = (docs / "favicon.svg").read_bytes()
        self.assertLess(len(favicon), 1024)
        self.assertIsNotNone(BeautifulSoup(favicon, "html.parser").select_one("svg[viewbox] title"))

    def test_feedback_api_origin_is_allowed_on_all_pages(self) -> None:
        from bs4 import BeautifulSoup

        docs = Path(__file__).resolve().parents[1] / "docs"
        for name in NAV_PAGES:
            with self.subTest(page=name):
                page = BeautifulSoup((docs / name).read_text(), "html.parser")
                policy = page.select_one('meta[http-equiv="Content-Security-Policy"]')
                if policy is None:
                    self.fail("Missing Content-Security-Policy")
                directives = dict(item.strip().split(maxsplit=1) for item in str(policy["content"]).split(";"))
                self.assertIn("https://api.web3forms.com", directives["connect-src"].split())

    def test_consistent_navigation_and_current_page(self) -> None:
        from bs4 import BeautifulSoup

        docs = Path(__file__).resolve().parents[1] / "docs"
        for name in NAV_PAGES:
            with self.subTest(page=name):
                page = BeautifulSoup((docs / name).read_text(), "html.parser")
                header = page.select_one("body > header.nav-shell")
                if header is None:
                    self.fail("Missing shared navigation header")
                links = header.select('nav[aria-label="Primary"] a')
                self.assertEqual([link["href"] for link in links], list(NAV_LINKS))
                self.assertEqual([link.get_text(strip=True) for link in links], NAV_COPY["en-US"][4])
                self.assertEqual([link["href"] for link in header.select('[aria-current="page"]')], [name])
                self.assertEqual([label.get_text(strip=True) for label in header.select("label")],
                                 ["Language"])
                theme_btn = header.select_one("button#theme.nav-shell-theme")
                if theme_btn is None:
                    self.fail("Missing compact theme icon toggle button")
                self.assertEqual(theme_btn.get("data-theme-value"), "auto")
                self.assertIsNotNone(page.select_one("main > header.hero h1"))


@unittest.skipUnless(os.environ.get("RUN_A11Y") == "1", "requires opt-in Chromium and axe-core")
class NavigationAccessibilityTests(unittest.TestCase):
    def test_feedback_dialog_posts_only_opt_in_fields_and_restores_focus(self) -> None:
        from playwright.sync_api import Route, expect, sync_playwright

        from test_browser_export import ORIGIN, serve_profile

        external: list[str] = []
        submissions: list[dict[str, object]] = []

        def serve(route: Route) -> None:
            request = route.request
            if request.url == "https://api.web3forms.com/submit":
                headers = {"access-control-allow-origin": ORIGIN, "access-control-allow-headers": "content-type"}
                if request.method == "OPTIONS":
                    route.fulfill(status=204, headers=headers)
                    return
                submissions.append(json.loads(request.post_data or "{}"))
                route.fulfill(status=503, headers=headers, json={"success": False})
                return
            serve_profile(route, external)

        with sync_playwright() as pw, pw.chromium.launch() as browser:
            page = browser.new_page(viewport={"width": 375, "height": 812}, service_workers="block")
            page.route("**/*", serve)
            for route in NAV_PAGES:
                page.goto(f"{ORIGIN}/{route}")
                trigger = page.locator(".nav-shell-feedback")
                trigger.press("Enter")
                dialog = page.get_by_role("dialog")
                expect(dialog).to_be_visible()
                page.keyboard.press("Shift+Tab")
                expect(dialog.get_by_role("button", name="Close")).to_be_focused()
                page.keyboard.press("Tab")
                expect(dialog.get_by_label("Category")).to_be_focused()
                page.keyboard.press("Escape")
                expect(dialog).to_have_count(0)
                expect(trigger).to_be_focused()
            page.evaluate("""() => {
                sessionStorage.setItem('resume', 'private-resume-fixture');
                sessionStorage.setItem('token', 'private-token-fixture');
            }""")
            trigger.press("Enter")
            expect(dialog).to_be_visible()
            page.evaluate("""() => {
                document.querySelector('dialog.feedback-dialog').close();
                document.querySelector('.nav-shell-feedback').click();
            }""")
            expect(dialog).to_be_visible()
            expect(page.locator("dialog.feedback-dialog")).to_have_count(1)
            expect(dialog.get_by_label("Category")).to_be_focused()
            dialog.get_by_label("Message").fill("Synthetic feedback")
            dialog.get_by_role("button", name="Send feedback").click()
            issue = dialog.get_by_role("link", name="Open GitHub Issue")
            expect(issue).to_have_attribute("href", re.compile(r"^https://github\.com/.+/issues/new\?"))
            self.assertNotIn("Synthetic feedback", issue.get_attribute("href") or "")
            self.assertEqual(len(submissions), 1)
            payload = submissions[0]
            self.assertEqual(
                set(payload), {"access_key", "subject", "message", "category", "page", "locale", "botcheck"},
            )
            self.assertEqual(payload["message"], "Synthetic feedback")
            self.assertNotIn("private-", json.dumps(payload))
            for locale, label in (("pt-BR", "Enviar feedback"), ("es-MX", "Enviar comentarios")):
                page.keyboard.press("Escape")
                expect(dialog).to_have_count(0)
                page.locator("#locale").select_option(locale)
                trigger.press("Enter")
                expect(dialog.get_by_role("button", name=label)).to_be_visible()
            blank = browser.new_page(service_workers="block")
            blank.route("**/*", serve)
            blank.route(f"{ORIGIN}/feedback-config.mjs", lambda route: route.fulfill(
                content_type="text/javascript", body=(
                    "export const WEB3FORMS_ACCESS_KEY = '';"
                    "export const WEB3FORMS_ENDPOINT = 'https://api.web3forms.com/submit';"
                    "export const FEEDBACK_ISSUE_REPO = 'alexandrepezzini/ai-job-radar-template';"
                ),
            ))
            blank.goto(f"{ORIGIN}/index.html")
            blank.locator(".nav-shell-feedback").click()
            expect(blank.get_by_role("link", name="Open GitHub Issue")).to_be_visible()
            self.assertEqual(len(submissions), 1)
        self.assertEqual(external, [])

    def test_guide_card_and_navigation_at_both_viewports(self) -> None:
        from playwright.sync_api import expect, sync_playwright

        from test_browser_export import ORIGIN, serve_profile

        external: list[str] = []
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            page = browser.new_page(service_workers="block")
            page.route("**/*", lambda route: serve_profile(route, external))
            for width in (375, 1280):
                page.set_viewport_size({"width": width, "height": 812})
                for locale, (_, menu, _, _, labels) in NAV_COPY.items():
                    with self.subTest(width=width, locale=locale):
                        page.goto(f"{ORIGIN}/setup.html")
                        page.locator("#locale").select_option(locale)
                        card = page.locator("main .modes")
                        expect(card.get_by_role("link")).to_have_count(1)
                        expect(card.get_by_role("link")).to_have_attribute("href", "profile.html")
                        details = page.locator("#local-setup")
                        for expanded in (False, True):
                            if expanded:
                                details.locator(":scope > summary").click()
                            self.assertTrue(details.evaluate("""node => node === node.parentElement.lastElementChild &&
                                [...node.parentElement.children].filter(child => child.checkVisibility())
                                    .every(child => child.innerText.trim() && child.getBoundingClientRect().height > 0)
                            """))
                        for index, (route, label) in enumerate(zip(NAV_LINKS, labels, strict=True)):
                            if index:
                                page.goto(f"{ORIGIN}/setup.html")
                                page.locator("#locale").select_option(locale)
                            if width == 375:
                                page.get_by_role("button", name=menu, exact=True).click()
                            page.locator("#primary-navigation").get_by_role("link", name=label, exact=True).click()
                            expect(page).to_have_url(f"{ORIGIN}/{route}")
        self.assertEqual(external, [])

    def test_shared_navigation_locales_themes_and_keyboard(self) -> None:
        from playwright.sync_api import expect, sync_playwright

        from test_browser_export import ORIGIN, serve_profile

        external: list[str] = []
        axe = AXE_PATH.read_text()
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            page = browser.new_page(viewport={"width": 375, "height": 812}, service_workers="block")
            page.route("**/*", lambda route: serve_profile(route, external))
            for name in NAV_PAGES:
                page.set_viewport_size({"width": 375, "height": 812})
                page.goto(f"{ORIGIN}/{name}")
                page.evaluate(axe)
                header = page.locator(".nav-shell")
                toggle = header.locator(".nav-shell-toggle")
                nav = header.locator("nav")
                expect(toggle).to_have_attribute("aria-controls", "primary-navigation")
                if name != NAV_PAGES[0]:
                    expect(header.locator("#theme")).to_have_attribute("data-theme-value", "dark")
                for locale, (primary, menu, language, theme_label, links) in NAV_COPY.items():
                    with self.subTest(page=name, locale=locale):
                        locale_select = header.locator("#locale, #language")
                        locale_select.select_option(locale)
                        expect(locale_select).to_have_accessible_name(language)
                        expect(header.locator("#theme")).to_have_accessible_name(re.compile(rf"^{re.escape(theme_label)}:"))
                        expect(toggle).to_have_accessible_name(menu)
                        expect(nav).to_have_attribute("aria-label", primary)
                        expect(nav.locator("a")).to_have_text(links)
                        expect(nav).to_be_hidden()
                        expect(toggle).to_have_attribute("aria-expanded", "false")
                        toggle.press("Enter")
                        expect(toggle).to_have_attribute("aria-expanded", "true")
                        page.keyboard.press("Tab")
                        expect(nav.locator("a").first).to_be_focused()
                        for theme in ("light", "dark"):
                            theme_btn = header.locator("#theme")
                            for _ in range(3):
                                if theme_btn.get_attribute("data-theme-value") == theme:
                                    break
                                theme_btn.click()
                            self.assertEqual(theme_btn.get_attribute("data-theme-value"), theme)
                            expect(page.locator("html")).to_have_attribute("data-theme", theme)
                            self.assertTrue(page.evaluate("document.documentElement.scrollWidth === innerWidth"))
                            self.assertTrue(header.evaluate("""node =>
                                [...node.querySelectorAll('a, button, select')].every(control =>
                                    Math.min(control.offsetWidth, control.offsetHeight) >= 24) &&
                                parseFloat(getComputedStyle(node.querySelector('nav')).gap) >= 8
                            """))
                            self.assertEqual(header.evaluate("""async node => (await axe.run(node, {
                                runOnly: ['color-contrast']
                            })).violations.map(v => v.id)"""), [])
                        nav.locator("a").first.press("Escape")
                        expect(nav).to_be_hidden()
                        expect(toggle).to_have_attribute("aria-expanded", "false")
                        expect(toggle).to_be_focused()
                page.set_viewport_size({"width": 960, "height": 812})
                expect(toggle).to_be_hidden()
                self.assertTrue(all(link.is_visible() for link in nav.locator("a").all()))
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth === innerWidth"))
        self.assertEqual(external, [])

    def test_cross_page_layout_and_header_consistency(self) -> None:
        from playwright.sync_api import sync_playwright

        from test_browser_export import ORIGIN, serve_profile

        external: list[str] = []
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            page = browser.new_page(service_workers="block")
            page.route("**/*", lambda route: serve_profile(route, external))
            for width, height in ((1280, 800), (375, 812)):
                page.set_viewport_size({"width": width, "height": height})
                for theme in ("light", "dark"):
                    metrics: list[tuple[str, float, float, float, str]] = []
                    for name in NAV_PAGES:
                        page.goto(f"{ORIGIN}/{name}")
                        theme_btn = page.locator(".nav-shell #theme")
                        for _ in range(3):
                            if theme_btn.get_attribute("data-theme-value") == theme:
                                break
                            theme_btn.click()
                        self.assertEqual(theme_btn.get_attribute("data-theme-value"), theme)
                        measured = page.evaluate("""() => {
                            const nav = document.querySelector('body > header.nav-shell');
                            const main = document.querySelector('body > header.nav-shell + main');
                            const hero = document.querySelector('main > header.hero');
                            return {
                                navH: nav ? nav.getBoundingClientRect().height : 0,
                                mainW: main ? main.getBoundingClientRect().width : 0,
                                heroW: hero ? hero.getBoundingClientRect().width : 0,
                                heroBg: hero ? getComputedStyle(hero).backgroundColor : '',
                            };
                        }""")
                        metrics.append((
                            name,
                            float(measured["navH"]),
                            float(measured["mainW"]),
                            float(measured["heroW"]),
                            str(measured["heroBg"]),
                        ))
                    nav_heights = [item[1] for item in metrics]
                    main_widths = [item[2] for item in metrics]
                    hero_widths = [item[3] for item in metrics]
                    hero_bgs = {item[4] for item in metrics}
                    with self.subTest(viewport=f"{width}x{height}", theme=theme):
                        self.assertLessEqual(
                            max(nav_heights) - min(nav_heights), 2.0,
                            f"Header height drift across pages ({width}px {theme}): {metrics}",
                        )
                        self.assertLessEqual(
                            max(main_widths) - min(main_widths), 2.0,
                            f"Main container width drift across pages ({width}px {theme}): {metrics}",
                        )
                        self.assertGreater(
                            min(hero_widths), 250.0, f"Missing hero banner ({width}px {theme}): {metrics}"
                        )
                        self.assertLessEqual(
                            max(hero_widths) - min(hero_widths), 2.0,
                            f"Hero banner width drift across pages ({width}px {theme}): {metrics}",
                        )
                        self.assertEqual(
                            len(hero_bgs), 1, f"Inconsistent hero banner colors ({width}px {theme}): {metrics}"
                        )
        self.assertEqual(external, [])


@unittest.skipUnless(os.environ.get("RUN_A11Y") == "1", "requires opt-in Chromium and axe-core")
class ProfileReviewAccessibilityTests(unittest.TestCase):
    def test_stepper_keyboard_navigation_and_mobile_accessibility(self) -> None:
        from playwright.sync_api import expect, sync_playwright

        from test_browser_export import ORIGIN, serve_profile

        panels = ("documents", "profile-step", "save-step", "alerts-step", "scan-step")
        external: list[str] = []
        axe = AXE_PATH.read_text()
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            for scheme in ("light", "dark"):
                with browser.new_context(
                    viewport={"width": 375, "height": 812}, color_scheme=scheme, service_workers="block",
                ) as context:
                    context.route("**/*", lambda route: serve_profile(route, external))
                    page = context.new_page()
                    for locale in ("en-US", "pt-BR", "es-MX"):
                        page.goto(f"{ORIGIN}/profile.html")
                        page.locator("#locale").select_option(locale)
                        page.evaluate(axe)
                        nav = page.locator("#setup-stepper")
                        current = nav.locator('[aria-current="step"]')
                        expect(page.locator('#save-step #publication')).to_have_count(1)
                        expect(page.locator('#publication')).to_be_hidden()
                        for index, panel_id in enumerate(panels, 1):
                            with self.subTest(scheme=scheme, locale=locale, step=index):
                                button = nav.locator(f'[data-step="{index}"]')
                                page.locator("#theme").press("Tab")
                                expect(page.locator(".nav-shell-github")).to_be_focused()
                                page.keyboard.press("Tab")
                                expect(page.locator(".nav-shell-feedback")).to_be_focused()
                                for _ in range(index):
                                    page.keyboard.press("Tab")
                                expect(button).to_be_focused()
                                expect(current).to_have_count(1)
                                expect(current).to_have_attribute("data-step", str(max(1, index - 1)))
                                page.keyboard.press("Enter" if index % 2 else "Space")
                                panel = page.locator(f"#{panel_id}")
                                heading = panel.get_by_role("heading", level=2).first
                                expect(heading).to_be_focused()
                                expect(heading).to_be_in_viewport(ratio=1)
                                self.assertTrue(heading.evaluate("node => node.matches(':focus-visible')"))
                                expect(current).to_have_count(1)
                                expect(button).to_have_attribute("aria-current", "step")
                                for candidate in panels:
                                    section = page.locator(f"#{candidate}")
                                    if candidate == panel_id:
                                        expect(section).to_be_visible()
                                    else:
                                        expect(section).to_be_hidden()
                                size = button.bounding_box()
                                self.assertIsNotNone(size)
                                if size is not None:
                                    self.assertGreaterEqual(min(size["width"], size["height"]), 24)
                                if index == 2:
                                    page.locator("#gemini summary").click()
                                    names = {
                                        "en-US": ("Suggest more job titles", "Check ATS readiness"),
                                        "pt-BR": ("Sugerir mais cargos", "Verificar preparo para ATS"),
                                        "es-MX": ("Sugerir más puestos", "Comprobar preparación para ATS"),
                                    }
                                    for name in names[locale]:
                                        control = panel.get_by_role("button", name=name, exact=True)
                                        expect(control).to_be_visible()
                                        self.assertTrue(control.evaluate(
                                            "node => Math.min(node.offsetWidth, node.offsetHeight) >= 24"
                                        ))
                                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                                self.assertEqual(page.evaluate("""async () => (await axe.run()).violations
                                    .map(({id, nodes}) => [id, nodes.map(node => node.target)])"""), [])
                        nav.locator('[data-step="1"]').press("Enter")
                        expect(page.locator("#documents-title")).to_be_focused()
                        expect(current).to_have_attribute("data-step", "1")
        self.assertEqual(external, [])

    def test_extract_refills_only_blank_fields_and_previews_redacted_document(self) -> None:
        from playwright.sync_api import Route, expect, sync_playwright

        docs = AXE_PATH.parents[2] / "docs"
        origin = "https://profile-fixture.invalid"
        external: list[str] = []

        def serve(route: Route) -> None:
            path = docs / unquote(urlsplit(route.request.url).path).lstrip("/")
            kinds = {".mjs": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml"}
            if route.request.url.startswith('https://generativelanguage.googleapis.com/'):
                headers = {'access-control-allow-origin': origin,
                           'access-control-allow-headers': 'content-type, x-goog-api-key'}
                if route.request.method == 'OPTIONS':
                    route.fulfill(status=204, headers=headers)
                elif (route.request.method == 'POST' and
                      urlsplit(route.request.url).path == '/v1beta/models/gemini-3.8-flash:generateContent'):
                    payload = route.request.post_data_json
                    config = payload.get("generationConfig") if isinstance(payload, dict) else None
                    self.assertIsInstance(config, dict)
                    if isinstance(config, dict):
                        self.assertEqual(config.get("responseMimeType"), "application/json")
                    route.fulfill(json={"candidates": [{
                        "finishReason": "STOP", "content": {"parts": [{"text": json.dumps("Synthetic draft")}]},
                    }]}, headers=headers)
                else:
                    external.append(route.request.url)
                    route.abort()
            elif (route.request.url.startswith(f"{origin}/") and path.resolve().is_relative_to(docs.resolve())
                and path.suffix in kinds and path.is_file()):
                route.fulfill(path=path, content_type=kinds[path.suffix])
            else:
                external.append(route.request.url)
                route.abort()

        fixture = (
            "# Experience\n* Support Engineer | 2021-2024\n"
            "<img src=x onerror=alert(1)> fixture@example.test 🚀\n\n"
            "SKILLS\nJira=3\nName: Python\n" + "x" * 500
        )
        expected = (fixture.replace("fixture@example.test", "[EMAIL_REMOVED]")
                    .replace("Name: Python", "Name: [NAME_REMOVED]"))
        cases: tuple[tuple[Literal['light', 'dark'], str], ...] = (
            ('light', 'en-US'), ('dark', 'pt-BR'), ('light', 'es-MX'),
        )
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            for theme, locale in cases:
                with self.subTest(theme=theme, locale=locale), browser.new_context(
                    viewport={"width": 375, "height": 812}, color_scheme=theme, service_workers="block",
                ) as context:
                    context.route("**/*", serve)
                    page = context.new_page()
                    page.goto(f"{origin}/profile.html")
                    page.locator("#locale").select_option(locale)
                    page.locator("#resume").set_input_files({
                        "name": "fixture.md", "mimeType": "text/markdown", "buffer": fixture.encode(),
                    })
                    page.locator("#manual-profile").press("Enter")
                    expect(page.locator("#review-title")).to_be_focused()
                    titles = page.locator("#titles")
                    skills = page.locator("#skills")
                    titles.fill("previous title")
                    titles.clear()
                    skills.fill("  ")
                    page.locator('#setup-stepper [data-step="1"]').click()
                    page.locator("#extract").click()
                    expect(page.locator("#review-title")).to_be_focused()
                    review = page.locator("#review")
                    expect(review).to_have_value(expected)
                    self.assertEqual(titles.input_value(), "support engineer")
                    self.assertEqual(skills.input_value(), "support=0\njira=3")

                    edit = page.locator("#review-tab-edit")
                    highlight = page.locator("#review-tab-highlight")
                    edit.focus()
                    page.keyboard.press("ArrowRight")
                    expect(highlight).to_be_focused()
                    page.keyboard.press("Tab")
                    panel = page.locator("#review-highlight-panel")
                    expect(panel).to_be_focused()
                    preview = page.locator("#review-highlight-text")
                    expect(preview.get_by_role("heading", level=3)).to_have_text(["Experience", "SKILLS"])
                    expect(preview.locator("mark")).to_have_text(["[EMAIL_REMOVED]", "[NAME_REMOVED]"])
                    expect(preview).to_contain_text("<img src=x onerror=alert(1)>")
                    self.assertEqual(preview.locator("img").count(), 0)
                    expect(page.locator("#review-redaction-count")).to_contain_text("2")
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                    self.assertTrue(panel.evaluate("el => el.scrollWidth <= el.clientWidth"))
                    page.evaluate(AXE_PATH.read_text())
                    violations = page.evaluate("async () => (await axe.run()).violations.map(({id}) => id)")
                    self.assertEqual(violations, [])

                    highlight.focus()
                    page.keyboard.press("Home")
                    expect(edit).to_be_focused()
                    expect(review).to_have_value(expected)
                    review.fill("## Updated\n[ID_REMOVED]")
                    highlight.click()
                    expect(preview.get_by_role("heading", level=3)).to_have_text("Updated")
                    expect(preview.locator("mark")).to_have_text("[ID_REMOVED]")
                    expect(page.locator("#review-redaction-count")).to_contain_text("1")
                    expect(page.locator("#review-char-count")).to_contain_text("23")

                    titles.fill("Manual title")
                    skills.fill("Linux=8")
                    page.locator('#setup-stepper [data-step="1"]').click()
                    page.locator("#extract").click()
                    expect(page.locator("#review-title")).to_be_focused()
                    expect(review).to_have_value(expected)
                    expect(titles).to_have_value("Manual title")
                    expect(skills).to_have_value("Linux=8")

                    page.locator('#gemini summary').click()
                    page.locator('#gemini-key').fill('synthetic-key')
                    page.locator('#gemini-consent').check()
                    page.locator('#gemini-generate').click()
                    draft = page.locator('#gemini-draft')
                    expect(draft).to_have_value('Synthetic draft')
                    expect(page.locator(
                        '#gemini-controls:has(#gemini-generate) + #gemini-status + #gemini-session',
                    )).to_be_visible()
                    for editor in (review, draft):
                        expect(editor).to_have_class('document-sheet')
                        self.assertLessEqual(editor.evaluate('el => el.getBoundingClientRect().width'), 375)
                        self.assertEqual(editor.evaluate('el => getComputedStyle(el).padding'), '20px 24px')
                    text = '<img src=x onerror=alert(1)> fixture@example.test\nEdited draft'
                    draft.fill(text)
                    download = page.locator('#gemini-download-md')
                    download.focus()
                    with page.expect_download() as downloaded:
                        page.keyboard.press('Enter')
                    self.assertEqual(downloaded.value.suggested_filename, 'resume_draft.md')
                    self.assertEqual(downloaded.value.path().read_text(), text)
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
                    self.assertEqual(page.evaluate('async () => (await axe.run()).violations.map(v => v.id)'), [])
                    page.evaluate('() => { window.print = () => {}; }')
                    page.locator('#gemini-print').click()
                    page.emulate_media(media='print')
                    expect(page.locator('main')).to_be_hidden()
                    sheet = page.locator('#gemini-print-sheet')
                    expect(sheet).to_be_visible()
                    self.assertEqual(sheet.locator('#gemini-print-text').text_content(), text)
                    self.assertEqual(sheet.locator('img').count(), 0)
                    expect(review).to_have_value(expected)
                    page.evaluate("() => window.dispatchEvent(new Event('afterprint'))")
                    expect(sheet).to_be_hidden()
                    expect(sheet.locator('#gemini-print-text')).to_be_empty()
        self.assertEqual(external, [])


@unittest.skipUnless(os.environ.get("RUN_A11Y") == "1", "requires opt-in Chromium and axe-core")
class WizardAccessibilityTests(unittest.TestCase):
    def test_role_discovery_preserves_selection_and_updates_linkedin_search(self) -> None:
        from playwright.sync_api import Route, expect, sync_playwright

        with (
            SetupServer(("127.0.0.1", 0)) as server,
            patch("web_setup._read_saved_profile", return_value={}),
            patch("web_setup._read_profile_uploads", return_value="Experience\n- Managed Kubernetes"),
            sync_playwright() as playwright,
        ):
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                origin = f"http://127.0.0.1:{server.server_port}"
                browser = playwright.chromium.launch()
                try:
                    page = browser.new_page(viewport={"width": 375, "height": 812}, service_workers="block")
                    page.route("**/*", lambda route: (
                        route.continue_() if route.request.url.startswith(f"{origin}/") else route.abort()
                    ))
                    page.route(f"{origin}/preview-roles", lambda route: route.fulfill(
                        json={"roles": ["Support Engineer"], "summary": ""},
                    ))
                    pending: list[Route] = []

                    def hold_discovery(route: Route) -> None:
                        pending.append(route)

                    page.route(f"{origin}/discover-roles", hold_discovery)
                    page.goto(f"{origin}/?token={server.setup_token}")
                    page.locator("#lang-sel").select_option("pt-BR")
                    page.locator("#cv_file").set_input_files({
                        "name": "fixture.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4\n%%EOF\n",
                    })
                    page.locator("#btn-n2").click()
                    search = page.get_by_role("button", name="Buscar mais cargos")
                    titles = page.locator("#titles")
                    results = page.locator("#role-search-results")
                    status = page.get_by_role("status")
                    href = page.locator("#linkedin-alert-link")
                    page.locator("#geo").fill("Brazil")
                    expect(titles).to_have_value("Support Engineer")
                    search.press("Enter")
                    busy = page.locator("#btn-role-search")
                    expect(busy).to_be_disabled()
                    expect(busy).to_have_attribute("aria-busy", "true")
                    expect(status).to_have_text("Consultando feeds públicos…")
                    self.assertEqual(len(pending), 1)
                    pending.pop().fulfill(json={
                        "suggestions": [
                            {"title": title, "company": "Example Co", "location": "Brazil", "skills": ["api"],
                             "gaps": []}
                            for title in ("Solutions Support Engineer", "Developer Support Engineer")
                        ],
                        "sources": [{"name": "Example feed", "jobs": 2, "status": "partial"}],
                    })
                    expect(busy).to_be_enabled()
                    self.assertIsNone(busy.get_attribute("aria-busy"))
                    expect(results).to_be_visible()
                    expect(page.locator("#role-search-partial")).to_be_visible()
                    expect(status).to_have_text("Selecione os cargos que deseja adicionar.")
                    page.get_by_role("button", name="Selecionar todos").press("Enter")
                    expect(results.get_by_role("checkbox", checked=True)).to_have_count(2)
                    expect(titles).to_have_value("Support Engineer")
                    results.get_by_role("checkbox", name="Developer Support Engineer", exact=False).press("Space")
                    page.get_by_role("button", name="Adicionar selecionados").press("Enter")
                    expect(titles).to_have_value("Support Engineer, Solutions Support Engineer")
                    confirmation = page.locator("#role-search-confirmation")
                    expect(confirmation).to_have_text("Cargos adicionados à lista de cargos-alvo.")
                    expect(confirmation).to_be_visible()
                    expect(confirmation).to_be_focused()
                    expect(results).not_to_have_attribute("open", "")
                    add = page.get_by_role("button", name="Adicionar selecionados")
                    expect(add).to_be_hidden()
                    page.locator("#role-search-results summary").press("Enter")
                    expect(add).to_be_visible()
                    expect(results.get_by_role("checkbox", checked=True)).to_have_count(0)
                    add.press("Enter")
                    expect(status).to_have_text("Selecione pelo menos um cargo para adicionar.")
                    expect(add).to_be_visible()
                    expect(page.locator("#linkedin-alert-roles li")).to_have_text([
                        "Support Engineer", "Solutions Support Engineer",
                    ])
                    parsed = urlsplit(href.get_attribute("href") or "")
                    self.assertEqual((parsed.scheme, parsed.hostname, parsed.path), (
                        "https", "www.linkedin.com", "/jobs/search/",
                    ))
                    self.assertEqual(parse_qs(parsed.query), {
                        "keywords": ['"Support Engineer" OR "Solutions Support Engineer"'],
                        "location": ["Brazil"], "f_WT": ["2"],
                    })
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
                    search.press("Enter")
                    expect(busy).to_be_disabled()
                    self.assertEqual(len(pending), 1)
                    pending.pop().fulfill(status=503, json={})
                    expect(page.get_by_role("alert")).to_have_text("Não foi possível concluir a prévia.")
                    expect(results).to_be_hidden()
                    expect(results.get_by_role("checkbox", include_hidden=True)).to_have_count(0)
                    expect(titles).to_have_value("Support Engineer, Solutions Support Engineer")
                    expect(busy).to_be_enabled()
                    page.get_by_role("button", name="Sugerir mais cargos").click()
                    chip = page.get_by_role("button", name="Adicionar DevOps Engineer")
                    expect(chip).to_be_visible()
                    expect(titles).to_have_value("Support Engineer, Solutions Support Engineer")
                    chip.press("Enter")
                    expect(titles).to_have_value("Support Engineer, Solutions Support Engineer, DevOps Engineer")
                finally:
                    browser.close()
            finally:
                server.shutdown()
                worker.join(timeout=5)

    def test_search_preferences_align_across_viewports_and_locales(self) -> None:
        from playwright.sync_api import sync_playwright

        with (
            SetupServer(("127.0.0.1", 0)) as server,
            patch("web_setup._read_saved_profile", return_value={}),
            sync_playwright() as playwright,
        ):
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                origin = f"http://127.0.0.1:{server.server_port}"
                browser = playwright.chromium.launch()
                try:
                    page = browser.new_page(service_workers="block")
                    page.route("**/*", lambda route: (
                        route.continue_() if route.request.url.startswith(f"{origin}/") else route.abort()
                    ))
                    page.route(f"{origin}/preview-roles", lambda route: route.fulfill(
                        json={"roles": [], "summary": ""},
                    ))
                    page.goto(f"{origin}/?token={server.setup_token}")
                    page.locator("#cv_file").set_input_files({
                        "name": "fixture.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4\n%%EOF\n",
                    })
                    page.locator("#btn-n2").click()
                    for locale in ("en-US", "pt-BR", "es-MX"):
                        page.locator("#lang-sel").select_option(locale)
                        for width in (375, 640, 1100):
                            with self.subTest(locale=locale, width=width):
                                page.set_viewport_size({"width": width, "height": 900})
                                boxes = page.locator(
                                    "#step-2 :is(#min_usd, #min_brl, #min_fit, #max_age, #start_hour, #end_hour)"
                                ).evaluate_all("""nodes => nodes.map(node => {
                                    const {left, top, right, bottom} = node.getBoundingClientRect();
                                    return {left, top, right, bottom};
                                })""")
                                self.assertEqual(len(boxes), 6)
                                for first, second in zip(boxes[::2], boxes[1::2], strict=True):
                                    if width == 375:
                                        self.assertAlmostEqual(first["left"], second["left"], delta=1)
                                        self.assertGreaterEqual(second["top"], first["bottom"])
                                    else:
                                        self.assertAlmostEqual(first["top"], second["top"], delta=1)
                                        self.assertAlmostEqual(first["bottom"], second["bottom"], delta=1)
                                        self.assertGreater(second["left"], first["right"])
                                self.assertGreaterEqual(boxes[2]["top"], max(boxes[0]["bottom"], boxes[1]["bottom"]))
                                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                finally:
                    browser.close()
            finally:
                server.shutdown()
                worker.join(timeout=5)

    def test_theme_preference_is_local_and_storage_failures_are_safe(self) -> None:
        from playwright.sync_api import expect, sync_playwright

        with (
            SetupServer(("127.0.0.1", 0)) as server,
            patch("web_setup._read_saved_profile", return_value={}),
            sync_playwright() as playwright,
        ):
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                origin = f"http://127.0.0.1:{server.server_port}"
                url = f"{origin}/?token={server.setup_token}"
                browser = playwright.chromium.launch()
                try:
                    page = browser.new_page(color_scheme="light", service_workers="block")
                    page.route("**/*", lambda route: (
                        route.continue_() if route.request.url.startswith(f"{origin}/") else route.abort()
                    ))
                    page.goto(url)
                    theme = page.locator("#theme-sel")
                    root = page.locator("html")
                    expect(theme).to_have_value("auto", timeout=2000)
                    self.assertIsNone(root.get_attribute("data-theme"))
                    page.emulate_media(color_scheme="dark")
                    expect(root).to_have_css("color-scheme", "dark")
                    page.locator("details", has=page.locator("#quick_gemini_key")).locator("summary").click()
                    page.locator("#quick_gemini_key").fill("synthetic-gemini-value")
                    theme.select_option("light")
                    expect(root).to_have_attribute("data-theme", "light")
                    expect(root).to_have_css("color-scheme", "light")
                    self.assertTrue(theme.evaluate("el => el.form === null && !el.hasAttribute('name')"))
                    self.assertEqual(page.evaluate("Object.entries(localStorage)"), [["ai-job-radar-theme", "light"]])
                    page.reload()
                    expect(theme).to_have_value("light")
                    expect(root).to_have_css("color-scheme", "light")
                    theme.select_option("auto")
                    self.assertIsNone(root.get_attribute("data-theme"))
                    expect(root).to_have_css("color-scheme", "dark")
                    self.assertEqual(page.evaluate("localStorage.length"), 0)
                    page.reload()
                    expect(theme).to_have_value("auto")
                    page.evaluate("localStorage.setItem('ai-job-radar-theme', 'invalid')")
                    page.reload()
                    expect(theme).to_have_value("auto")
                    self.assertIsNone(root.get_attribute("data-theme"))
                    expect(root).to_have_css("color-scheme", "dark")
                    page.add_init_script("""Object.defineProperty(window, 'localStorage', {
                        get() { throw new DOMException('Storage blocked', 'SecurityError'); }
                    });""")
                    page.reload()
                    expect(theme).to_have_value("auto")
                    expect(root).to_have_css("color-scheme", "dark")
                    theme.select_option("light")
                    expect(root).to_have_css("color-scheme", "light")
                    theme.select_option("auto")
                    expect(root).to_have_css("color-scheme", "dark")
                    page.locator("#lang-sel").select_option("pt-BR")
                    expect(root).to_have_attribute("lang", "pt-BR")
                finally:
                    browser.close()
            finally:
                server.shutdown()
                worker.join(timeout=5)

    def test_wizard_steps_and_locales(self) -> None:
        cases: tuple[tuple[str, Literal["light", "dark"]], ...] = (
            ("auto", "light"), ("auto", "dark"), ("light", "dark"), ("dark", "light"),
        )
        for theme, os_scheme in cases:
            with self.subTest(theme=theme, os_scheme=os_scheme):
                self._check_wizard_steps(theme, os_scheme)

    def _check_wizard_steps(self, theme: str, os_scheme: Literal["light", "dark"]) -> None:
        from playwright.sync_api import expect, sync_playwright

        self.assertTrue(AXE_PATH.is_file(), f"Missing verified axe-core asset: {AXE_PATH}")
        axe_digest = hashlib.sha256(AXE_PATH.read_bytes()).hexdigest()
        self.assertEqual(axe_digest, "7dbfabdfc6062936d79c873ddbb5f811a1219fca3928bd8cc9dd81f1e65f4720")
        locales = {
            "en-US": ("en", "Theme", ["Auto", "Light", "Dark"]),
            "pt-BR": ("pt-BR", "Tema", ["Automático", "Claro", "Escuro"]),
            "es-MX": ("es-MX", "Tema", ["Automático", "Claro", "Oscuro"]),
        }
        with (
            SetupServer(("127.0.0.1", 0)) as server,
            patch("web_setup._read_saved_profile", return_value={}),
            sync_playwright() as playwright,
        ):
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                origin = f"http://127.0.0.1:{server.server_port}"
                browser = playwright.chromium.launch()
                try:
                    page = browser.new_page(viewport={"width": 375, "height": 812}, service_workers="block")
                    page.route("**/*", lambda route: (
                        route.continue_() if route.request.url.startswith(f"{origin}/") else route.abort()
                    ))
                    page.route(f"{origin}/preview-roles", lambda route: route.fulfill(
                        json={"roles": [], "summary": ""},
                    ))
                    page.emulate_media(color_scheme=os_scheme, reduced_motion="reduce")
                    # Supply the local axe bundle as a same-origin fixture for the wizard's strict CSP.
                    axe_url = f"{origin}/test-axe-{axe_digest}.js"
                    page.route(axe_url, lambda route: route.fulfill(
                        path=str(AXE_PATH), content_type="application/javascript",
                    ))
                    page.goto(f"{origin}/?token={server.setup_token}")
                    expect(page.locator("svg.radar[aria-hidden=true]")).to_be_visible()
                    expect(page.locator(".hero #ui-warn")).to_be_visible()
                    page.keyboard.press("Tab")
                    language = page.locator("#lang-sel")
                    expect(language).to_be_focused()
                    expect(language).to_have_css("outline-style", "solid")
                    page.keyboard.press("Tab")
                    theme_select = page.locator("#theme-sel")
                    expect(theme_select).to_be_focused(timeout=2000)
                    expect(theme_select).to_have_css("outline-style", "solid")
                    theme_select.select_option(theme)
                    root = page.locator("html")
                    effective_theme = os_scheme if theme == "auto" else theme
                    if theme == "auto":
                        self.assertIsNone(root.get_attribute("data-theme"))
                    else:
                        expect(root).to_have_attribute("data-theme", theme)
                    expect(root).to_have_css("color-scheme", effective_theme)
                    expected_canvas = "rgb(237, 243, 248)" if effective_theme == "light" else "rgb(16, 25, 34)"
                    expect(page.locator("body")).to_have_css("background-color", expected_canvas)
                    expect(page.locator("#pfill")).to_have_css("transition-duration", "0s")
                    nonce = page.locator("script[nonce]").evaluate("script => script.nonce")
                    page.evaluate("""async ({url, nonce}) => {
                        await new Promise((resolve, reject) => {
                            const script = document.createElement('script');
                            script.src = url;
                            script.nonce = nonce;
                            script.onload = resolve;
                            script.onerror = reject;
                            document.head.append(script);
                        });
                    }""", {"url": axe_url, "nonce": nonce})
                    page.locator("#cv_file").set_input_files({
                        "name": "fixture.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4\n%%EOF\n",
                    })
                    fixture_value = "synthetic-gemini-value"
                    page.locator("details", has=page.locator("#quick_gemini_key")).locator("summary").click()
                    page.locator("#quick_gemini_key").fill(fixture_value)
                    for locale, (lang, theme_label, theme_options) in locales.items():
                        language.select_option(locale)
                        expect(root).to_have_attribute("lang", lang)
                        expect(theme_select).to_have_accessible_name(theme_label)
                        expect(theme_select.locator("option")).to_have_text(theme_options)
                        expect(theme_select).to_have_value(theme)
                        bounds = theme_select.bounding_box()
                        if bounds is None:
                            self.fail("Theme selector is not visible")
                        self.assertGreaterEqual(bounds["width"], 24)
                        self.assertGreaterEqual(bounds["height"], 24)
                        self.assertLessEqual(bounds["x"] + bounds["width"], 375)
                        for step in (1, 2, 3):
                            with self.subTest(locale=locale, step=step):
                                page.locator(f"#step-{step}").wait_for(state="visible", timeout=5000)
                                if step > 1:
                                    expect(page.locator(f"#leg-{step}")).to_be_focused()
                                markers = page.locator(".step-markers span").evaluate_all("""nodes => {
                                    const fill = getComputedStyle(document.getElementById('pfill')).backgroundColor;
                                    return nodes.map(node => getComputedStyle(node).backgroundColor === fill);
                                }""")
                                self.assertEqual(markers, [index == step for index in (1, 2, 3)])
                                if step == 2:
                                    region = page.locator("#geo")
                                    region.clear()
                                    page.locator("#btn-n3").press("Enter")
                                    expect(page.locator("#error-msg")).not_to_be_empty()
                                    expect(region).to_have_attribute("aria-invalid", "true")
                                    expect(region).to_be_focused()
                                widths = page.evaluate("""() => ({
                                    viewport: window.innerWidth,
                                    height: window.innerHeight,
                                    document: document.documentElement.scrollWidth,
                                    overflowing: Array.from(document.body.querySelectorAll('*')).filter(node => {
                                        const rect = node.getBoundingClientRect();
                                        const right = rect.left + Math.max(rect.width, node.scrollWidth);
                                        return rect.width > 0 && right > window.innerWidth + 1;
                                    }).slice(0, 20).map(node => node.id || `${node.tagName}.${node.className}`)
                                })""")
                                self.assertEqual((widths["viewport"], widths["height"]), (375, 812))
                                self.assertLessEqual(widths["document"], widths["viewport"], widths)
                                if step == 3:
                                    # Stress the translated button independently of platform font metrics.
                                    publication = page.locator("#btn-publication-target")
                                    fits = publication.evaluate("""button => {
                                        const previous = button.textContent;
                                        button.textContent = 'PublicationDestinationVerification'.repeat(3);
                                        try {
                                            return button.offsetWidth <= button.parentElement.clientWidth &&
                                                button.scrollWidth <= button.clientWidth;
                                        } finally {
                                            button.textContent = previous;
                                        }
                                    }""")
                                    self.assertTrue(fits, "Publication control must fit with wider font metrics")
                                    draft_option = page.locator("#optimize-on-save-option span")
                                    draft_widths = draft_option.evaluate("""label => {
                                        const previous = label.textContent;
                                        label.textContent = 'optimized_resume_suggestion.md'.repeat(3);
                                        try {
                                            return {
                                                labelRight: label.getBoundingClientRect().right,
                                                rowRight: label.parentElement.getBoundingClientRect().right,
                                                content: label.scrollWidth,
                                                box: label.clientWidth,
                                            };
                                        } finally {
                                            label.textContent = previous;
                                        }
                                    }""")
                                    self.assertLessEqual(
                                        draft_widths["labelRight"], draft_widths["rowRight"], draft_widths,
                                    )
                                    self.assertLessEqual(draft_widths["content"], draft_widths["box"], draft_widths)
                                violations = page.evaluate("""async () => (await axe.run({runOnly: {
                                    type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
                                }})).violations.map(v => ({
                                    id: v.id, impact: v.impact, nodes: v.nodes.map(n => n.target)
                                }))""")
                                self.assertEqual(violations, [])
                            if step == 1:
                                page.locator("#btn-n2").click()
                            elif step == 2:
                                page.locator("#geo").fill("Brazil")
                                page.locator("#btn-n3").click()
                        self.assertEqual(page.locator("#gemini_key").input_value(), fixture_value)
                        self.assertEqual(page.locator("#gemini_key").get_attribute("type"), "password")
                        self.assertTrue(page.locator("#gemini-key-carried").is_visible())
                        self.assertFalse(page.locator("#gemini_opt_in").is_checked())
                        page.locator("#btn-p2").click()
                        self.assertEqual(page.locator("#geo").input_value(), "Brazil")
                        page.locator("#btn-p1").click()
                    page.locator("#btn-n2").click()
                    page.locator("#btn-n3").click()
                    page.locator("#gemini_key").clear()
                    page.locator("#btn-p2").click()
                    page.locator("#btn-n3").click()
                    self.assertEqual(page.locator("#gemini_key").input_value(), "")
                    self.assertTrue(page.locator("#gemini-key-carried").is_hidden())
                finally:
                    browser.close()
            finally:
                server.shutdown()
                worker.join(timeout=5)


@unittest.skipUnless(os.environ.get("RUN_A11Y") == "1", "requires opt-in Chromium and axe-core")
class ATSOptimizerAccessibilityTests(unittest.TestCase):
    def test_mobile_optimizer_locales_themes_and_contact_lifetime(self) -> None:
        from io import BytesIO

        from playwright.sync_api import Route, expect, sync_playwright
        from pypdf import PdfReader

        origin = "http://ats-fixture.test"
        docs = Path(__file__).resolve().parents[1] / "docs"
        assets = {
            "/ats-optimizer.html": "text/html",
            "/ats-optimizer.mjs": "text/javascript",
            "/interview-simulator.mjs": "text/javascript",
            "/profile-gemini.mjs": "text/javascript",
            "/status-banner.mjs": "text/javascript",
            "/ats-optimizer.css": "text/css",
            "/profile.css": "text/css",
            "/status-banner.css": "text/css",
            "/nav-shell.css": "text/css",
            "/favicon.svg": "image/svg+xml",
            "/nav-shell.mjs": "text/javascript",
            "/locale-pref.mjs": "text/javascript",
            "/demo-data.mjs": "text/javascript",
            "/og-image.png": "image/png",
            "/profile-data.mjs": "text/javascript",
            "/profile-suggestions.mjs": "text/javascript",
            "/pdf-extract.mjs": "text/javascript",
            "/session-keys.mjs": "text/javascript",
        }

        def serve(route: Route) -> None:
            path = urlsplit(route.request.url).path
            if route.request.url.startswith(origin + "/") and path in assets:
                route.fulfill(path=docs / path[1:], content_type=assets[path])
            else:
                route.abort()

        with sync_playwright() as pw, pw.chromium.launch() as browser:
            page = browser.new_page(viewport={"width": 375, "height": 812})
            page.route("**/*", serve)
            page.add_init_script("""(() => {
                sessionStorage.setItem('ats-job-context', JSON.stringify({
                    title: 'Support Engineer', company: 'Fixture Company', description_excerpt: 'Kubernetes'
                }));
                globalThis.geminiRequests = [];
                globalThis.fetch = async (url, options) => {
                    globalThis.geminiRequests.push({url, body: options.body || ''});
                    if (globalThis.failTailor) return new Response('', {status: 503});
                    await new Promise(resolve => {
                        globalThis.finishTailor = resolve;
                        document.documentElement.dataset.fixtureTailoring = 'waiting';
                    });
                    return new Response(JSON.stringify({
                        candidates: [{finishReason: 'STOP', content: {parts: [{text: JSON.stringify({
                            tailored_resume: 'Experience\\n- Delivered Python automation for cloud reliability' +
                                '\\n- Used SQL\\n- Supported a fixture.',
                            missing_gaps: []
                        })}]}}]
                    }));
                };
            })()""")
            page.goto(origin + "/ats-optimizer.html")
            expect(page.locator("#ats-job")).to_have_value("Support Engineer\nFixture Company\nKubernetes")
            self.assertIsNone(page.evaluate("sessionStorage.getItem('ats-job-context')"))
            page.locator("#upload").set_input_files({
                "name": "fixture.txt", "mimeType": "text/plain",
                "buffer": (
                    b"Contact\nFixture Candidate\nfixture@example.invalid\n(LinkedIn)\nTop Skills\n"
                    b"Page 1 of 5\n"
                    b"Summary\nSenior engineer with 11+ years of hands-\n"
                    b"on experience specializing in high-severity incident management,\n"
                    b"cloud troubleshooting, observability, and cyber defense. Throughout\n"
                    b"a career in enterprise cloud reliability, delivered measurable uptime.\n"
                    b"page 2 of 5\n"
                    b"Certifications\nSpring Boot 3: best practices\nand REST API security\n"
                    b"CCNA: Introduction to Networks\nBlockchain Advanced\n"
                    b"Experience\n- Used Python\n"
                ),
            })
            expect(page.locator("#resume-text")).not_to_contain_text("Page 1 of 5")
            expect(page.locator("#resume-text")).not_to_contain_text("page 2 of 5")
            expect(page.locator("#contact")).to_have_value("Fixture Candidate\nfixture@example.invalid")
            page.locator("#analyze").click()
            sheet = page.locator(".ats-sheet")
            expect(sheet.get_by_role("heading", name="Fixture Candidate")).to_be_visible()
            for artifact in ("Contact", "(LinkedIn)", "Top Skills", "Page 1 of 5", "page 2 of 5"):
                expect(sheet).not_to_contain_text(artifact)
            summary_paragraphs = sheet.locator("section:has(h3:text-is('Summary')) p")
            expect(summary_paragraphs).to_have_count(1)
            expect(summary_paragraphs.first).to_contain_text("hands-on experience")
            expect(summary_paragraphs.first).to_contain_text("delivered measurable uptime.")
            cert_paragraphs = sheet.locator("section:has(h3:text-is('Certifications')) p")
            expect(cert_paragraphs).to_have_count(3)
            expect(cert_paragraphs.nth(0)).to_have_text("Spring Boot 3: best practices and REST API security")
            expect(cert_paragraphs.nth(1)).to_have_text("CCNA: Introduction to Networks")
            expect(cert_paragraphs.nth(2)).to_have_text("Blockchain Advanced")
            page.set_viewport_size({"width": 1280, "height": 812})
            summary_fill = sheet.evaluate("""node => {
                const p = node.querySelector(':scope > section p');
                const range = document.createRange();
                range.selectNodeContents(p);
                const style = getComputedStyle(node);
                const inner = node.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
                return range.getBoundingClientRect().width / inner;
            }""")
            self.assertGreaterEqual(summary_fill, 0.85)
            page.set_viewport_size({"width": 375, "height": 812})
            page.locator("#resume-text").fill(
                "Sample Person\nsample@example.com\nPage 1 of 2\nExperience\n- Used SQL\n- Used Python\n"
                "- SAMPLE\nPERSON supported a fixture.\n"
            )
            contact = page.locator("#contact")
            expect(contact).to_have_value("Sample Person\nsample@example.com")
            page.locator("#ats-job").fill("Kubernetes <img src=x> SAMPLE PERSON sample@example.com")
            page.locator("#analyze").click()
            expect(page.locator("#draft")).to_have_value(
                "Sample Person\nsample@example.com\n\nExperience\n- Used SQL\n- Used Python\n"
                "- SAMPLE\nPERSON supported a fixture.\n"
            )
            for value in ("sample", "person", "sample@example.com", "page 1 of 2"):
                self.assertNotIn(value, page.locator("#gemini-prompt-preview").input_value().lower())
            article = page.locator("article.ats-sheet")
            expect(article.get_by_role("heading", name="Sample Person")).to_be_visible()
            expect(article.locator("li")).to_contain_text(["Used SQL", "Used Python", "SAMPLE"])
            for width in (375, 1280):
                page.set_viewport_size({"width": width, "height": 812})
                self.assertTrue(page.locator("#results, textarea:visible").evaluate_all(
                    "nodes => nodes.every(node => node.getBoundingClientRect().width >= 280)"
                ))
            page.set_viewport_size({"width": 375, "height": 812})
            self.assertEqual(page.locator("img").count(), 0)
            exact_prompt = page.locator("#gemini-prompt-preview").input_value()
            page.locator("#key").fill("synthetic")
            expect(page.locator("#gemini-session")).to_be_visible()
            expect(page.locator("#tailor")).to_be_disabled()
            page.locator("#tailor").dispatch_event("click")
            self.assertEqual(page.evaluate("globalThis.geminiRequests.length"), 0)
            page.locator("#review").check()
            prompt_preview = page.locator("#gemini-prompt-preview")
            prompt_preview.evaluate("(node, text) => { node.value = text + ' Sample Person'; }", exact_prompt)
            page.locator("#tailor").click()
            self.assertEqual(page.evaluate("globalThis.geminiRequests.length"), 0)
            prompt_preview.evaluate("(node, text) => { node.value = text; }", exact_prompt)
            expect(page.locator("#diagnostic-panel")).to_have_attribute("data-tone", "info")
            self.assertGreaterEqual(
                page.locator("#diagnostic-panel [role=status]").evaluate("node => node.getBoundingClientRect().width"),
                200,
            )
            page.locator("#tailor").click()
            expect(page.locator("#tailor-status")).to_have_attribute("data-tone", "progress")
            self.assertGreaterEqual(page.locator("#tailor-status").evaluate("node => node.offsetWidth"), 260)
            self.assertGreaterEqual(
                page.locator("#tailor-status [role=status]").evaluate("node => node.getBoundingClientRect().width"),
                200,
            )
            expect(page.locator("html")).to_have_attribute("data-fixture-tailoring", "waiting")
            page.evaluate("globalThis.finishTailor()")
            expect(page.locator("#tailor-status")).to_have_attribute("data-tone", "success")
            expect(page.locator("#draft")).to_have_value(
                "Sample Person\nsample@example.com\n\nExperience\n"
                "- Delivered Python automation for cloud reliability\n- Used SQL\n- Supported a fixture.\n"
            )
            expect(article).to_contain_text("Delivered Python automation for cloud reliability")
            expect(page.locator("#key")).to_have_value("")
            expect(page.locator("#gemini-session")).to_be_visible()
            self.assertEqual(page.evaluate("localStorage.length"), 0)
            sent = page.evaluate("JSON.parse(globalThis.geminiRequests[0].body).contents[0].parts[0].text")
            self.assertEqual(sent, exact_prompt)
            for value in ("sample", "person", "sample@example.com"):
                self.assertNotIn(value, sent.lower())
            page.emulate_media(media="print")
            expect(article).to_be_visible()
            expect(page.locator(".nav-shell")).to_be_hidden()
            self.assertEqual(article.evaluate("node => getComputedStyle(node).fontSize"), "13.3333px")
            pdf = PdfReader(BytesIO(page.pdf(format="A4")))
            self.assertEqual(len(pdf.pages), 1)
            printed = pdf.pages[0].extract_text()
            self.assertIn("sample@example.com", printed)
            self.assertIn("Delivered Python automation", printed)
            self.assertNotIn("Tailor with Gemini", printed)
            self.assertNotIn("A4 (estimated)", printed)
            page.emulate_media(media="screen")
            # Verify default-on A4 pagination preview and multi-page break indicators without leaking textContent.
            page.set_viewport_size({"width": 1280, "height": 812})
            expect(page.locator("#a4-preview-toggle")).to_be_checked()
            expect(article).to_have_attribute("data-a4-preview", "true")
            expect(page.locator("#a4-page-count")).to_contain_text("1 page")
            long_resume = "Sample Person\nsample@example.com\nExperience\n" + "\n".join(
                f"- Delivered enterprise cloud reliability milestone {i} across multi-region clusters with 99.9% SLA."
                for i in range(1, 55)
            )
            page.locator("#resume-text").fill(long_resume)
            page.locator("#analyze").click()
            expect(page.locator("#a4-page-count")).to_contain_text("pages")
            self.assertGreaterEqual(article.locator("[data-a4-break-label]").count(), 1)
            expect(article).not_to_contain_text("Page 2")
            page.locator("#a4-preview-toggle").uncheck()
            expect(article).to_have_attribute("data-a4-preview", "false")
            page.locator("#a4-preview-toggle").check()
            expect(article).to_have_attribute("data-a4-preview", "true")
            page.set_viewport_size({"width": 375, "height": 812})
            # Reuse the session-stored Gemini key without re-entering #key.
            page.evaluate("globalThis.failTailor = true")
            page.locator("#review").check()
            page.locator("#tailor").click()
            expect(page.locator("#tailor-status")).to_have_attribute("data-tone", "error")
            expect(page.locator("#tailor-status [role=alert]")).not_to_be_empty()
            self.assertGreaterEqual(
                page.locator("#tailor-status [role=alert]").evaluate("node => node.getBoundingClientRect().width"),
                200,
            )
            page.locator("#clear-gemini-key").click()
            expect(page.locator("#gemini-session")).to_be_hidden()
            self.assertIsNone(page.evaluate("sessionStorage.getItem('ai-job-radar:session-key:gemini')"))
            page.evaluate(AXE_PATH.read_text())
            for locale in ("en-US", "pt-BR", "es-MX"):
                page.locator("#locale").select_option(locale)
                for theme in ("auto", "light", "dark"):
                    with self.subTest(locale=locale, theme=theme):
                        btn = page.locator("#theme")
                        for _ in range(3):
                            if btn.get_attribute("data-theme-value") == theme:
                                break
                            btn.click()
                        self.assertEqual(btn.get_attribute("data-theme-value"), theme)
                        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                        self.assertEqual(page.evaluate("async () => (await axe.run()).violations.map(v => v.id)"), [])
            page.evaluate("dispatchEvent(new PageTransitionEvent('pagehide'))")
            for field in ("#contact", "#resume-text", "#draft", "#gemini-prompt-preview"):
                expect(page.locator(field)).to_have_value("")

    def test_local_wizard_optimizer_reviews_and_exports_at_375px(self) -> None:
        from playwright.sync_api import expect, sync_playwright

        with (
            SetupServer(("127.0.0.1", 0)) as server,
            patch("web_setup._read_saved_profile", return_value={}),
            sync_playwright() as pw,
            pw.chromium.launch() as browser,
        ):
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                origin = f"http://127.0.0.1:{server.server_port}"
                page = browser.new_page(viewport={"width": 375, "height": 812}, service_workers="block")
                page.route("**/*", lambda route: (
                    route.continue_() if route.request.url.startswith(f"{origin}/") else route.abort()
                ))
                page.goto(f"{origin}/?token={server.setup_token}")
                summary = page.locator("#ats-panel > summary")
                summary.focus()
                summary.press("Enter")
                page.locator("#ats-resume").fill("Sample Person\nsample@example.invalid\nExperience\n- Used Python\n")
                page.locator("#ats-job").fill("Python Kubernetes")
                page.locator("#ats-analyze").click()
                expect(page.locator("#ats-gaps")).to_have_text("kubernetes")
                expect(page.locator("#ats-sheet h2")).to_have_text("Sample Person")
                expect(page.locator("#ats-sheet ul li")).to_have_text("Used Python")
                expect(page.locator("#ats-a4-toggle")).to_be_checked()
                expect(page.locator("#ats-sheet")).to_have_attribute("data-a4-preview", "true")
                expect(page.locator("#ats-a4-count")).to_contain_text("1 page")
                page.locator("#ats-a4-toggle").uncheck()
                expect(page.locator("#ats-sheet")).to_have_attribute("data-a4-preview", "false")
                page.locator("#ats-a4-toggle").check()
                expect(page.locator("#ats-sheet")).to_have_attribute("data-a4-preview", "true")
                self.assertNotIn("sample@example.invalid", page.locator("#ats-prompt").input_value())
                page.evaluate(AXE_PATH.read_text())
                for locale in ("en-US", "pt-BR", "es-MX"):
                    page.locator("#lang-sel").select_option(locale)
                    for theme in ("auto", "light", "dark"):
                        with self.subTest(locale=locale, theme=theme):
                            page.locator("#theme-sel").select_option(theme)
                            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                            self.assertEqual(page.evaluate("""async () => (await axe.run('#ats-panel', {runOnly: {
                                type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']
                            }})).violations.map(v => v.id)"""), [])
                with page.expect_download() as download:
                    page.locator("#ats-download").click()
                self.assertIn("sample@example.invalid", download.value.path().read_text())
            finally:
                server.shutdown()
                worker.join()
