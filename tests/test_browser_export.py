from __future__ import annotations

import json
import os
import unittest
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, unquote, urlsplit

from bs4 import BeautifulSoup

from test_browser_pdf import synthetic_pdf

DOCS = Path(__file__).resolve().parents[1] / "docs"
ORIGIN = "https://export-test.invalid"


if TYPE_CHECKING:
    from playwright.sync_api import Route


def serve_profile(route: Route, external: list[str]) -> None:
    url = route.request.url
    path = DOCS / unquote(urlsplit(url).path).lstrip("/")
    if not url.startswith(ORIGIN + "/") or not path.resolve().is_relative_to(DOCS) or not path.is_file():
        external.append(url)
        route.abort()
        return
    kinds = {
        ".mjs": "text/javascript", ".css": "text/css", ".html": "text/html",
        ".svg": "image/svg+xml", ".png": "image/png",
    }
    route.fulfill(path=path, content_type=kinds[path.suffix])


class BrowserExportTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("RUN_A11Y") == "1", "requires opt-in Chromium and axe-core")
    def test_profile_suggestions_drop_and_mobile_accessibility(self) -> None:
        from playwright.sync_api import expect, sync_playwright

        expected = {
            "en-US": ("0 means the duration is unknown", "Open LinkedIn", "only in this tab"),
            "pt-BR": ("0 indica duração desconhecida", "Abrir LinkedIn", "apenas nesta aba"),
            "es-MX": ("0 indica que no se conoce la duración", "Abrir LinkedIn", "en esta pestaña"),
        }
        axe = (DOCS.parent / "tests/vendor/axe-4.11.1.min.js").read_text()
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                external: list[str] = []
                theme_backgrounds: set[str] = set()
                for scheme in ("light", "dark"):
                    context = browser.new_context(viewport={"width": 375, "height": 812}, color_scheme=scheme,
                                                  service_workers="block", reduced_motion="reduce")
                    context.route("**/*", lambda route: serve_profile(route, external))
                    page = context.new_page()
                    for locale, (unknown, link_label, reentry) in expected.items():
                        with self.subTest(scheme=scheme, locale=locale):
                            page.goto(f"{ORIGIN}/profile.html")
                            page.locator("#locale").select_option(locale)
                            expect(page.locator("html")).to_have_attribute("lang", locale)
                            guide = page.locator('#connections-help')
                            expect(guide).to_contain_text('Connections.csv')
                            expect(guide).to_contain_text('10 MiB')
                            expect(guide).to_contain_text('150')
                            steps_label = {'en-US': 'Get a copy of your data', 'pt-BR': 'Obter uma cópia',
                                           'es-MX': 'Obtener una copia'}
                            expect(guide).to_contain_text(steps_label[locale])
                            steps = page.locator("#setup-stepper")
                            self.assertIsNone(page.locator("#linkedin-search").get_attribute("href"))
                            growth = page.locator("#growth")
                            page.locator("#resume").focus()
                            page.keyboard.press("Tab")
                            expect(growth).to_be_focused()
                            drop = page.evaluate_handle("""text => {
                                const files = new DataTransfer();
                                files.items.add(new File([text], '<b>fixture</b>.md', {type: 'text/markdown'}));
                                return files;
                            }""", "Title: Support Engineer\nJira=3\nPython\nfixture@example.test")
                            page.dispatch_event("#resume-drop", "drop", {"dataTransfer": drop})
                            drop.dispose()
                            expect(page.locator("#resume-file")).to_contain_text("<b>fixture</b>.md")
                            self.assertEqual(page.locator("#resume-file b").count(), 0)
                            self.assertRegex(page.locator("#resume-file").inner_text(), r"\d")
                            page.locator("#extract").click()
                            expect(page.locator("#review-title")).to_be_focused()
                            expect(page.locator("#suggestions-help")).to_contain_text(unknown)
                            expect(page.locator("#titles")).to_have_value("support engineer")
                            expect(page.locator("#skills")).to_have_value("support=0\njira=3\npython=0")
                            self.assertNotIn("fixture@example.test", page.locator("#review").input_value())
                            page.locator("#titles").fill("Escalation Engineer, Support Engineer")
                            page.locator("#skills").fill("python=8")
                            page.locator("#region").fill("México")
                            page.locator('#profile-step [data-go="3"]').click()
                            page.locator("#confirmed").check()
                            steps.locator('[data-step="1"]').click()
                            growth.set_input_files({"name": "extra.md", "mimeType": "text/markdown",
                                                    "buffer": b"Docker"})
                            expect(page.locator("#confirmed")).not_to_be_checked()
                            expect(page.locator("#download-profile")).to_be_disabled()
                            expect(page.locator("#review")).to_have_value("")
                            page.locator("#extract").click()
                            expect(page.locator("#review")).to_have_value(
                                "Title: Support Engineer\nJira=3\nPython\n[EMAIL_REMOVED]\n\n# Growth\n\nDocker"
                            )
                            expect(page.locator("#titles")).to_have_value("Escalation Engineer, Support Engineer")
                            expect(page.locator("#skills")).to_have_value("python=8")
                            steps.locator('[data-step="5"]').click()
                            link = page.locator("#linkedin-search")
                            expect(link).to_be_visible()
                            expect(link).to_contain_text(link_label)
                            url = urlsplit(link.get_attribute("href") or "")
                            self.assertEqual((url.scheme, url.netloc, url.path),
                                             ("https", "www.linkedin.com", "/jobs/search/"))
                            self.assertEqual(parse_qs(url.query), {
                                "keywords": ['"Escalation Engineer" OR "Support Engineer"'],
                                "location": ["México"], "f_WT": ["2"],
                            })
                            expect(link).to_have_attribute("target", "_blank")
                            self.assertIn("noreferrer", (link.get_attribute("rel") or "").split())
                            if scheme == "light" and locale == "en-US":
                                href = url.geturl()
                                context.route(href, lambda route: route.fulfill(body="Offline fixture"))
                                with context.expect_event(
                                    "response", predicate=lambda res, expected=href: res.url == expected
                                ) as nav:
                                    link.click()
                                self.assertNotIn("referer", nav.value.request.headers)
                            steps.locator('[data-step="2"]').click()
                            studio_labels = {
                                'en-US': 'Create a Gemini API key', 'pt-BR': 'Crie uma chave da API do Gemini',
                                'es-MX': 'Crea una clave de la API de Gemini',
                            }
                            page.locator('#gemini summary').click()
                            studio = page.locator('#gemini-studio-link')
                            expect(studio).to_contain_text(studio_labels[locale])
                            expect(studio).to_have_attribute('href', 'https://aistudio.google.com/api-keys')
                            expect(studio).to_have_attribute('target', '_blank')
                            expect(studio).to_have_attribute('rel', 'noopener noreferrer')
                            page.locator('#profile-step [data-go="3"]').click()
                            page.locator("#publication summary").click()
                            visibility = {'en-US': 'Select Private', 'pt-BR': 'Selecione Private',
                                          'es-MX': 'Selecciona Private'}
                            notice = page.locator('#private-copy-help')
                            expect(notice).to_contain_text(visibility[locale])
                            expect(notice).to_contain_text('Public')
                            expect(page.locator('#create-private-copy')).to_have_attribute(
                                'aria-describedby', 'private-copy-help',
                            )
                            expect(page.locator('#telegram-credential-help')).to_contain_text('@BotFather')
                            telegram = page.locator('#telegram-credential-help')
                            expect(telegram).to_contain_text('/newbot')
                            expect(telegram).to_contain_text('api.telegram.org')
                            expect(telegram).to_contain_text('getUpdates')
                            expect(telegram).to_contain_text('message.chat.id')
                            expect(telegram).not_to_contain_text('@userinfobot')
                            expect(page.locator('#gmail-credential-help')).to_contain_text('16')
                            expect(page.locator("#combined-token-help")).to_contain_text(reentry)
                            expect(page.locator('#github-repo + .token-checklist')).to_be_visible()
                            clear_label = {
                                'en-US': 'Clear session tokens', 'pt-BR': 'Limpar tokens da sessão',
                                'es-MX': 'Borrar los tokens de la sesión',
                            }[locale]
                            clear_button = page.get_by_role('button', name=clear_label)
                            expect(clear_button).to_be_hidden()
                            page.locator('#github-token').fill('synthetic-token')
                            expect(clear_button).to_be_visible()
                            clear_button.focus()
                            expect(clear_button).to_be_focused()
                            page.keyboard.press('Enter')
                            expect(clear_button).to_be_focused()
                            expect(page.locator('#github-token')).to_have_value('')
                            copy_link_labels = {
                                'en-US': 'Create a copy on GitHub (new tab)',
                                'pt-BR': 'Criar uma cópia no GitHub (nova aba)',
                                'es-MX': 'Crear una copia en GitHub (nueva pestaña)',
                            }
                            create = page.get_by_role('link', name=copy_link_labels[locale])
                            expect(create).to_have_attribute('target', '_blank')
                            expect(create).to_have_attribute('rel', 'noopener noreferrer')
                            expect(create).to_have_attribute(
                                'href', 'https://github.com/new?template_owner=alexandrepezzini'
                                '&template_name=ai-job-radar-template&visibility=private',
                            )
                            token_link = page.locator('#create-token-link')
                            expect(token_link).to_have_attribute(
                                'href', 'https://github.com/settings/personal-access-tokens')
                            expect(token_link).to_have_attribute('target', '_blank')
                            self.assertEqual(set((token_link.get_attribute('rel') or '').split()),
                                             {'noopener', 'noreferrer'})
                            copy_name = page.locator('#copy-token-name')
                            copy_repo = page.locator('#copy-token-repo')
                            for button in (copy_name, copy_repo):
                                expect(button).to_have_attribute('type', 'button')
                                self.assertTrue(button.get_attribute('aria-label'))
                            expect(copy_repo).to_be_disabled()
                            repo_name = page.locator('#token-repo-name')
                            expect(repo_name).to_have_text('<your-private-repo>')
                            page.locator('#github-repo').fill('<b>fixture</b>')
                            expect(repo_name).to_have_text('<your-private-repo>')
                            self.assertEqual(repo_name.locator('*').count(), 0)
                            page.locator('#github-repo').fill('https://github.com/example-user/private-radar.git/')
                            expect(repo_name).to_have_text('private-radar')
                            expect(copy_repo).to_be_enabled()
                            page.evaluate("""() => Object.defineProperty(navigator, 'clipboard', {
                              configurable: true, value: {writeText: async text => { window.copied = text; }}
                            })""")
                            token_link.focus()
                            page.keyboard.press('Tab')
                            expect(copy_name).to_be_focused()
                            page.keyboard.press('Enter')
                            copy_status = page.locator('#token-copy-status')
                            labels = {
                                'en-US': ('Copy private repository name', 'Private repository name copied.',
                                          'Could not copy'),
                                'pt-BR': ('Copiar nome do repositório privado', 'Nome do repositório privado copiado.',
                                          'Não foi possível copiar'),
                                'es-MX': ('Copiar nombre del repositorio privado',
                                          'Se copió el nombre del repositorio privado.', 'No se pudo copiar'),
                            }[locale]
                            expect(copy_status).not_to_be_empty()
                            self.assertEqual(page.evaluate('window.copied'), 'ai-job-radar-setup')
                            page.keyboard.press('Tab')
                            expect(copy_repo).to_be_focused()
                            expect(copy_repo).to_have_accessible_name(labels[0])
                            page.keyboard.press('Space')
                            expect(copy_status).to_have_text(labels[1])
                            self.assertEqual(page.evaluate('window.copied'), 'private-radar')
                            page.evaluate("() => { navigator.clipboard.writeText = async () => { throw Error(); }; }")
                            page.keyboard.press('Space')
                            expect(copy_status).to_contain_text(labels[2])
                            page.locator('#github-repo').fill(f'example-user/{"r" * 100}')
                            expect(repo_name).to_have_text('r' * 100)
                            expect(copy_status).to_be_empty()
                            checklist = page.locator('.token-checklist')
                            self.assertTrue(checklist.evaluate("""node => [...node.querySelectorAll('[data-t]')]
                              .every(item => item.textContent.trim() && item.textContent !== 'undefined')"""))
                            token = page.locator('#github-token')
                            expect(token.locator('xpath=following-sibling::*[1]')).to_have_attribute('id', 'token-help')
                            self.assertIn('token-help', (token.get_attribute('aria-describedby') or '').split())
                            expect(page.locator('#token-help')).to_contain_text('Contents: Read and write')
                            expect(page.locator('#token-help')).to_contain_text('Metadata: Read')
                            expect(page.locator('#token-verify-help')).to_contain_text('Metadata: Read')
                            expect(page.locator('#cron-help')).to_contain_text('Workflows: Read and write')
                            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                            theme_backgrounds.add(page.evaluate("getComputedStyle(document.body).backgroundColor"))
                            page.evaluate(axe)
                            violations = page.evaluate("""async () => (await axe.run({runOnly: {type: 'tag', values: [
                                'wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'
                            ]}})).violations.map(({id, nodes}) => [id, nodes.map(node => node.target)])""")
                            self.assertEqual(violations, [])
                            self.assertEqual(external, [])
                            steps.locator('[data-step="2"]').click()
                            page.locator("#titles").fill("https://example.test/invalid")
                            steps.locator('[data-step="5"]').click()
                            expect(link).to_be_hidden()
                            self.assertIsNone(link.get_attribute("href"))
                            steps.locator('[data-step="2"]').click()
                            page.locator("#titles").fill("")
                            steps.locator('[data-step="1"]').click()
                            page.locator("#extract").click()
                            expect(page.locator("#review-title")).to_be_focused()
                            expect(page.locator("#titles")).to_have_value("support engineer")
                            steps.locator('[data-step="5"]').click()
                            expect(link).to_be_visible()
                    context.close()
                self.assertEqual(len(theme_backgrounds), 2)
            finally:
                browser.close()

    @unittest.skipUnless(os.environ.get("RUN_A11Y") == "1", "requires opt-in Chromium and axe-core")
    def test_review_tabs_counters_and_atlassian_metadata(self) -> None:
        from playwright.sync_api import expect, sync_playwright

        expected = {
            "en-US": ("Edit text", "Highlight redactions", "Jobs & Audit", "Export metadata removed: 2"),
            "pt-BR": ("Editar texto", "Destacar dados ocultados", "Vagas e auditoria",
                      "Metadados de exportação removidos: 2"),
            "es-MX": ("Editar texto", "Resaltar datos ocultos", "Empleos y auditoría",
                      "Metadatos de exportación eliminados: 2"),
        }
        axe = (DOCS.parent / "tests/vendor/axe-4.11.1.min.js").read_text()
        fixture = (
            b"Support Engineer\nEmail: fixture@example.test\n"
            b"Exported from 00000000-0000-4000-8000-000000000001 by synthetic-user on 2026-12-10T16:02:14Z\n"
        )
        edited = "<img src=x onerror=alert(1)> [EMAIL_REMOVED] [NOT_A_MARKER] 🚀"
        with sync_playwright() as pw:
            with pw.chromium.launch() as browser:
                external: list[str] = []
                for theme, (locale, (edit, highlight, jobs, count)) in product(
                    ("auto", "light", "dark"), expected.items(),
                ):
                    with self.subTest(theme=theme, locale=locale):
                        context = browser.new_context(viewport={"width": 375, "height": 812}, color_scheme="dark",
                                                      service_workers="block", reduced_motion="reduce")
                        context.route("**/*", lambda route: serve_profile(route, external))
                        page = context.new_page()
                        page.goto(f"{ORIGIN}/profile.html")
                        page.locator("#locale").select_option(locale)
                        theme_btn = page.locator("#theme")
                        for _ in range(3):
                            if theme_btn.get_attribute("data-theme-value") == theme:
                                break
                            theme_btn.click()
                        self.assertEqual(theme_btn.get_attribute("data-theme-value"), theme)
                        page.locator(".nav-shell-toggle").click()
                        expect(page.get_by_role("link", name=jobs, exact=True)).to_have_attribute("href", "jobs.html")
                        page.keyboard.press("Escape")
                        page.locator("#resume").set_input_files({"name": "fixture.txt", "mimeType": "text/plain",
                                                                "buffer": fixture})
                        page.locator("#growth").set_input_files({"name": "growth.md", "mimeType": "text/markdown",
                                                                 "buffer": b"exported_from_atlassian_cloud\nJira=3"})
                        page.locator("#extract").click()
                        review = page.locator("#review")
                        expect(review).to_have_value("Support Engineer\nEmail: [EMAIL_REMOVED]\n\n# Growth\n\nJira=3")
                        expect(page.locator("#review-metadata-count")).to_have_text(count)
                        self.assertTrue(page.evaluate("""() => ['titles', 'region', 'skills'].every(id =>
                            document.getElementById(id).compareDocumentPosition(document.getElementById('review-tab-edit'))
                            & Node.DOCUMENT_POSITION_FOLLOWING)"""))
                        min_height = review.evaluate("el => parseFloat(getComputedStyle(el).minHeight)")
                        self.assertGreaterEqual(min_height, 260)
                        self.assertAlmostEqual(review.evaluate("""el => {
                            const style = getComputedStyle(el);
                            return parseFloat(style.lineHeight) / parseFloat(style.fontSize);
                        }"""), 1.65, places=2)
                        review.fill(edited)
                        expect(page.locator("#review-char-count")).to_contain_text(str(len(edited)))
                        expect(page.locator("#review-redaction-count")).to_contain_text("1")
                        edit_tab = page.get_by_role("tab", name=edit)
                        highlight_tab = page.get_by_role("tab", name=highlight)
                        edit_tab.focus()
                        page.keyboard.press("ArrowRight")
                        expect(highlight_tab).to_be_focused()
                        expect(highlight_tab).to_have_attribute("aria-selected", "true")
                        expect(review).to_be_hidden()
                        preview = page.get_by_role("tabpanel", name=highlight)
                        page.keyboard.press("Tab")
                        expect(preview).to_be_focused()
                        expect(preview).to_contain_text(edited)
                        expect(preview.locator("mark")).to_have_text("[EMAIL_REMOVED]")
                        self.assertEqual(preview.locator("img").count(), 0)
                        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                        page.evaluate(axe)
                        violations = page.evaluate("async () => (await axe.run()).violations.map(({id}) => id)")
                        self.assertEqual(violations, [])
                        highlight_tab.focus()
                        page.keyboard.press("Home")
                        expect(edit_tab).to_be_focused()
                        page.keyboard.press("Tab")
                        expect(review).to_be_focused()
                        expect(review).to_have_value(edited)
                        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                        violations = page.evaluate("async () => (await axe.run()).violations.map(({id}) => id)")
                        self.assertEqual(violations, [])
                        edit_tab.focus()
                        page.keyboard.press("End")
                        expect(highlight_tab).to_be_focused()
                        page.locator("#resume").set_input_files([])
                        expect(edit_tab).to_have_attribute("aria-selected", "true")
                        expect(preview).to_be_hidden()
                        expect(review).to_have_value("")
                        expect(page.locator("#review-metadata-count")).to_contain_text("0")
                        expect(page.locator("#review-redaction-count")).to_contain_text("0")
                self.assertEqual(external, [])

    def test_stepper_has_five_linked_panels(self) -> None:
        page = BeautifulSoup((DOCS / 'profile.html').read_text(), 'html.parser')
        links = page.select('#setup-stepper [data-step]')
        self.assertEqual(len(links), 5)
        self.assertEqual(len(page.select('#setup-stepper [aria-current="step"]')), 1)
        for link in links:
            panel_id = link.get('aria-controls')
            if not isinstance(panel_id, str):
                self.fail('Missing or invalid step panel ID')
            self.assertIsNotNone(page.find(id=panel_id))
        self.assertIsNotNone(page.select_one('#schedule option[value="12x"]'))

    def test_page_contract(self) -> None:
        page = BeautifulSoup((DOCS / "profile.html").read_text(), "html.parser")
        ids = [node.get("id") for node in page.select("[id]")]
        self.assertEqual(len(ids), len(set(ids)))
        for node in page.select("label[for]"):
            self.assertIn(node.get("for"), ids)
        self.assertEqual(len(page.select("main")), 1)
        self.assertEqual(
            {tag.parent.get('id') for tag in page.select('.status-banner > [role=status]') if tag.parent},
            {'status', 'parsed-repository', 'verified-destination', 'token-copy-status', 'session-token-status',
             'notify-session-status', 'gemini-session-status', 'gemini-status', 'gemini-action-status',
             'ats-status', 'publication-status', 'scan-progress'},
        )
        self.assertIsNotNone(page.select_one('#profile-step #ats-status > [role="status"]'))
        self.assertIsNotNone(page.select_one('#scan-step #scan-progress > [role="status"]'))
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
        if policy is None:
            self.fail("Missing Content-Security-Policy")
        directives = dict(item.strip().split(maxsplit=1) for item in str(policy["content"]).split(";"))
        self.assertEqual(
            directives["connect-src"].split(),
            ["'self'", "https://api.github.com", "https://generativelanguage.googleapis.com", "https://api.web3forms.com"],
        )

    @unittest.skipUnless(os.environ.get("RUN_A11Y") == "1", "requires opt-in Chromium and axe-core")
    def test_local_pdf_review_and_export(self) -> None:
        from playwright.sync_api import sync_playwright

        external: list[str] = []

        def serve(route: Route) -> None:
            serve_profile(route, external)

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                context = browser.new_context(viewport={"width": 375, "height": 900}, service_workers="block")
                context.route("**/*", serve)
                page = context.new_page()
                page.goto(f"{ORIGIN}/profile.html")
                page.locator("#resume").set_input_files({
                    "name": "fixture.pdf", "mimeType": "application/pdf",
                    "buffer": synthetic_pdf([
                        b"Support Engineer | sample@example.test", b"",
                        b"Exported from 00000000-0000-4000-8000-000000000001 "
                        b"by synthetic-user on 2026-12-10T16:02:14Z",
                        b"Jira=3",
                    ]),
                })
                page.locator("#growth").set_input_files({
                    "name": "growth.md", "mimeType": "text/markdown", "buffer": b"Improved runbooks.",
                })
                page.locator("#extract").click()
                from playwright.sync_api import expect

                expect(page.locator("#status")).to_have_text("Text is ready to review.")
                text = page.locator("#review").input_value()
                self.assertEqual(text, "Support Engineer | [EMAIL_REMOVED]\nJira=3\n\n# Growth\n\nImproved runbooks.")
                expect(page.locator("#review-metadata-count")).to_have_text("Export metadata removed: 1")
                page.locator("#titles").fill("Support Engineer")
                page.locator("#skills").fill("Jira=3")
                page.locator('#schedule').select_option('4x')
                page.locator('#utc-offset').select_option('5.75')
                page.locator('#profile-step [data-go="3"]').click()
                expect(page.locator('#export-title')).to_be_focused()
                self.assertTrue(page.locator("#download-profile").is_disabled())
                page.locator("#confirmed").check()
                with page.expect_download() as downloaded:
                    page.locator("#download-profile").click()
                self.assertEqual(downloaded.value.suggested_filename, "user_profile.json")
                data = json.loads(downloaded.value.path().read_text())
                self.assertEqual(data["experience_years"], {"jira": 3})
                self.assertEqual((data['frequency'], data['schedule'], data['utc_offset']), ('4x', '4x', 5.75))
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
                page.locator("#github-repo").fill("https://github.com/example-user/private-radar.git/")
                expect(page.locator('#parsed-repository')).to_have_text('example-user/private-radar')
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
                page.locator('#confirmed').uncheck()
                page.locator("#publish-consent").check()
                expect(page.locator('#publish')).to_be_disabled()
                expect(page.locator('#review-required')).to_contain_text('confirm your review in Step 3')
                expect(page.locator('#review-required')).to_be_visible()
                page.locator('#review-required a').click()
                expect(page.locator('#export-title')).to_be_focused()
                expect(page.locator('#export-title')).to_contain_text('Confirm your review')
                page.locator('#confirmed').check()
                expect(page.locator('#review-required')).to_be_hidden()
                expect(page.locator('#publish-consent')).not_to_be_checked()
                page.locator('#publish-consent').check()
                expect(page.locator('#publish')).to_be_enabled()
                self.assertEqual(calls, ["GET", "GET"])
                page.locator("#github-token").fill("synthetic-credential")
                page.locator("#publish").click()
                expect(page.locator("#publication-status")).to_contain_text("published in one commit")
                expect(page.locator("#github-token")).to_have_value("")
                self.assertEqual([method for method in calls if method != "GET"], ["POST", "POST", "PATCH"])
                page.locator('#setup-stepper [data-step="2"]').click()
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
