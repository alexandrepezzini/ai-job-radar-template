import hashlib
import os
import re
import unittest
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch

from bs4 import BeautifulSoup

import core_setup

if TYPE_CHECKING:
    from playwright.sync_api import Route

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/setup.html"
ORIGIN = "https://onboarding-test.invalid/"
ASSETS = {
    "setup.html": "text/html",
    "setup.css": "text/css",
    "setup.mjs": "text/javascript",
    "locale-pref.mjs": "text/javascript",
    "demo-data.mjs": "text/javascript",
    "favicon.svg": "image/svg+xml",
    "og-image.png": "image/png",
    "status-banner.css": "text/css",
    "nav-shell.css": "text/css",
    "nav-shell.mjs": "text/javascript",
    "status-banner.mjs": "text/javascript",
}


def serve_onboarding(route: "Route") -> None:
    name = route.request.url.removeprefix(ORIGIN)
    if name not in ASSETS:
        route.abort()
        return
    route.fulfill(path=PAGE.parent / name, content_type=ASSETS[name])


class OnboardingPageTests(unittest.TestCase):
    def test_pages_custom_domain_and_public_links(self) -> None:
        hostname = "hunter.p3zz1n1.com"
        self.assertEqual((PAGE.parent / "CNAME").read_bytes(), f"{hostname}\n".encode())
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"[interactive setup guide](https://{hostname}/)", readme)
        self.assertIn(f"[browser profile builder](https://{hostname}/profile.html)", readme)

    def test_browser_is_primary_and_terminal_is_collapsed(self) -> None:
        page = BeautifulSoup(PAGE.read_text(encoding='utf-8'), 'html.parser')
        cta = page.select_one('section.modes > a#browser-wizard.btn-primary')
        terminal = page.select_one('details#local-setup')
        if cta is None or terminal is None:
            self.fail('Missing browser CTA or terminal alternative')
        self.assertEqual(cta.get('href'), 'profile.html')
        self.assertEqual([link.get('href') for link in page.select('.modes a')], ['profile.html'])
        self.assertEqual(
            [link.get('href') for link in page.select('body > .nav-shell nav a')],
            ['profile.html', 'jobs.html', 'ats-optimizer.html', 'setup.html'],
        )
        self.assertIsNone(cta.find_parent('details'))
        self.assertNotIn('open', terminal.attrs)
        self.assertEqual(len(terminal.select('.stepper > li')), 3)
        self.assertEqual(len(terminal.select('#repo')), 1)
        self.assertIsNone(terminal.select_one('#owner'))

    def test_static_contract(self) -> None:
        text = PAGE.read_text(encoding="utf-8")
        page = BeautifulSoup(text, "html.parser")
        self.assertTrue(text.startswith("<!doctype html>"))
        self.assertEqual(re.findall(r"</?main\b[^>]*>", text), ["<main>", "</main>"])
        self.assertEqual(len(page.select("body > header.nav-shell + main")), 1)
        children = page.select("main > *")
        self.assertEqual([child.name for child in children], ["header", "noscript", "section", "details"])
        self.assertTrue(all(child.get_text(strip=True) for child in children))
        ids = [node.get("id") for node in page.select("[id]")]
        self.assertEqual(len(ids), len(set(ids)))
        for attribute in ("for", "aria-controls", "aria-labelledby", "aria-describedby"):
            for node in page.select(f"[{attribute}]"):
                self.assertTrue(set(str(node[attribute]).split()).issubset(ids))
        self.assertEqual(len(page.select('[role="tab"]')), 3)
        self.assertIsNotNone(page.select_one('#status > [role="status"]'))
        self.assertEqual({str(node["value"]) for node in page.select("#locale option")}, {"en-US", "pt-BR", "es-MX"})
        self.assertIsNone(page.find(re.compile(r"^(iframe|img|form)$")))
        self.assertEqual([(node.get("rel"), node.get("href")) for node in page.select("link")],
                         [(["icon"], "favicon.svg"), (["stylesheet"], "status-banner.css"),
                          (["stylesheet"], "setup.css"), (["stylesheet"], "nav-shell.css")])
        self.assertEqual([node["src"] for node in page.select("[src]")], ["setup.mjs", "nav-shell.mjs"])
        self.assertEqual(page.select("style, script:not([src])"), [])
        for node in page.find_all(True):
            self.assertFalse(any(attr.startswith("on") for attr in node.attrs))
        policy = page.select_one('meta[http-equiv="Content-Security-Policy"]')
        if policy is None:
            self.fail("Missing Content-Security-Policy meta tag")
        directives = dict(item.strip().split(maxsplit=1) for item in str(policy["content"]).split(";"))
        self.assertEqual(directives["script-src"], "'self'")
        self.assertEqual(directives["style-src"], "'self'")
        self.assertEqual(directives["connect-src"], "https://api.web3forms.com")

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
    def test_browser_redesign_themes_locales_and_honest_progress(self) -> None:
        from playwright.sync_api import expect, sync_playwright

        translations = {
            "en-US": ("Set up your private remote job radar in the browser or locally on your computer.",
                      ["No storage on this site", "Optional private GitHub publishing", "Browser or terminal setup"],
                      "Name format accepted", "Command ready"),
            "pt-BR": ("Configure seu radar privado de vagas remotas no navegador ou no seu computador.",
                      ["Este site não armazena dados", "Publicação opcional em um repositório privado no GitHub",
                       "Configuração pelo navegador ou terminal"], "Formato dos nomes aceito", "Comando pronto"),
            "es-MX": ("Configura tu radar privado de empleos remotos en el navegador o en tu computadora.",
                      ["Este sitio no almacena datos", "Publicación opcional en un repositorio privado en GitHub",
                       "Configuración desde el navegador o la terminal"],
                      "Formato de nombres aceptado", "Comando listo"),
        }
        axe = ROOT / "tests/vendor/axe-4.11.1.min.js"
        self.assertEqual(hashlib.sha256(axe.read_bytes()).hexdigest(),
                         "7dbfabdfc6062936d79c873ddbb5f811a1219fca3928bd8cc9dd81f1e65f4720")
        with sync_playwright() as playwright, playwright.chromium.launch() as browser:
            page = browser.new_page(viewport={"width": 375, "height": 812}, reduced_motion="reduce")
            page.route("**/*", serve_onboarding)
            page.goto(ORIGIN + "setup.html")
            radar = page.locator(".hero svg")
            self.assertEqual(radar.count(), 1, "A decorative radar belongs in the onboarding hero")
            self.assertTrue(radar.is_visible())
            self.assertEqual(radar.get_attribute("aria-hidden"), "true")
            self.assertEqual(page.locator(".mode-card").count(), 2)
            self.assertFalse(page.locator('#local-setup').evaluate('node => node.open'))
            page.locator('#local-setup > summary').click()
            self.assertEqual(page.locator(".stepper > li").count(), 3)
            self.assertFalse(page.evaluate("document.getAnimations().some(item => item.playState === 'running')"))
            page.evaluate(axe.read_text(encoding="utf-8"))
            surface_colors: set[str] = set()
            terminal_colors: set[str] = set()
            for scheme in ("light", "dark"):
                page.emulate_media(color_scheme=scheme, reduced_motion="reduce")
                surface_colors.add(page.locator("body").evaluate("node => getComputedStyle(node).backgroundColor"))
                terminal_colors.add(page.locator(".terminal-bar").evaluate(
                    "node => getComputedStyle(node).backgroundColor",
                ))
                for locale, (intro, trust, accepted, ready) in translations.items():
                    with self.subTest(scheme=scheme, locale=locale):
                        page.locator("#repo").clear()
                        page.locator("#locale").select_option(locale)
                        page.locator("#windows").click()
                        expect(page.locator(".terminal-shell")).to_have_text("PowerShell")
                        page.locator("#macos").click()
                        expect(page.locator(".terminal-shell")).to_have_text("Terminal / Bash")
                        expect(page.locator(".hero [data-t=intro]")).to_have_text(intro)
                        self.assertEqual(page.locator(".trust-pills li").all_inner_texts(), trust)
                        self.assertEqual(page.locator("#status").inner_text(), "")
                        self.assertTrue(page.locator('[data-t="commandReady"]').is_visible())
                        self.assertEqual(page.locator('[data-t="commandReady"]').inner_text(), ready)
                        self.assertFalse(page.locator('[data-t="formatAccepted"]').is_visible())
                        page.locator("#repo").fill("example-user")
                        self.assertTrue(page.locator("#copy").is_disabled())
                        self.assertTrue(page.locator("#input-error").is_visible())
                        self.assertFalse(page.locator('[data-t="commandReady"]').is_visible())
                        page.locator("#repo").fill("example-user/private-radar")
                        self.assertEqual(page.locator('[data-t="formatAccepted"]').inner_text(), accepted)
                        self.assertTrue(page.locator('[data-t="formatAccepted"]').is_visible())
                        self.assertTrue(page.locator(".terminal-bar #copy").is_enabled())
                        page.locator("#setup-panel").press("Tab")
                        expect(page.locator("#copy")).to_be_focused()
                        self.assertTrue(page.locator("#copy").evaluate("node => node.matches(':focus-visible')"))
                        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                        self.assertEqual(page.evaluate("""async () => (await axe.run({runOnly: {
                            type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
                        }})).violations.map(item => [item.id, item.nodes.map(node => node.target)])"""), [])
                for width in (375, 1280):
                    page.set_viewport_size({"width": width, "height": 812})
                    page.locator(".nav-shell-feedback").press("Tab")
                    cta = page.locator("#browser-wizard")
                    expect(cta).to_be_focused()
                    expect(cta).to_have_css("outline-style", "solid")
                    self.assertTrue(cta.evaluate("node => node.getBoundingClientRect().height >= 44"))
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth === innerWidth"))
                    self.assertEqual(cta.evaluate("""async node => (await axe.run(node, {
                        runOnly: ['color-contrast']
                    })).violations.map(v => v.id)"""), [])
                page.set_viewport_size({"width": 375, "height": 812})
            self.assertEqual(len(surface_colors), 2)
            self.assertEqual(len(terminal_colors), 1)

    @unittest.skipUnless(os.environ.get("RUN_A11Y") == "1", "requires opt-in Chromium and axe-core")
    def test_browser_locales_commands_and_keyboard(self) -> None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 375, "height": 812}, service_workers="block")
                page.route("**/*", serve_onboarding)
                external: list[str] = []
                expected_urls = {ORIGIN + name for name in ASSETS}
                page.on(
                    "request",
                    lambda request: external.append(request.url) if request.url not in expected_urls else None,
                )
                page.add_init_script("""Object.defineProperty(navigator, 'clipboard', {
                    value: {writeText: async text => { window.copiedCommand = text; }}
                });""")
                page.goto(ORIGIN + "setup.html")
                axe = ROOT / "tests/vendor/axe-4.11.1.min.js"
                self.assertEqual(hashlib.sha256(axe.read_bytes()).hexdigest(),
                                 "7dbfabdfc6062936d79c873ddbb5f811a1219fca3928bd8cc9dd81f1e65f4720")
                page.evaluate(axe.read_text(encoding="utf-8"))
                page.locator('#local-setup > summary').focus()
                page.keyboard.press('Enter')
                page.locator("#windows").focus()
                page.keyboard.press("ArrowRight")
                self.assertEqual(page.locator("[role=tab][aria-selected=true]").get_attribute("id"), "macos")
                page.locator("#repo").fill("https://github.com/example-user/private-radar.git/")
                self.assertEqual(page.locator('#repo-preview').inner_text(), 'example-user/private-radar')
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
                page.locator("#repo").fill("https://github.com/AlexandrePezzini/AI-Job-Radar-Template.git")
                self.assertTrue(page.locator("#copy").is_disabled())
                self.assertEqual(page.locator("#command").inner_text(), "")
                self.assertIn("copia privada", page.locator('[data-t="cloudMode"]').inner_text())
                builder = page.locator("#browser-wizard")
                self.assertEqual(builder.get_attribute("href"), "profile.html")
                self.assertEqual(builder.inner_text(), "Configurar en el navegador")
                self.assertIn("sin instalación", page.locator("#browser-wizard-title").inner_text())
                page.locator("#repo").fill("bad; command")
                self.assertNotIn("bad; command", page.locator("#command").inner_text())
                self.assertTrue(page.locator("#copy").is_disabled())
            finally:
                browser.close()
