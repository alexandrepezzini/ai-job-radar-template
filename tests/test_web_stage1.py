import io
import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from typing import TYPE_CHECKING
from contextlib import ExitStack
from email.message import Message
from http.server import HTTPServer, ThreadingHTTPServer
from threading import Lock
from unittest.mock import Mock, patch

import web_setup


TOKEN = "test-setup-token"
HOST = "127.0.0.1:8765"
ORIGIN = f"http://{HOST}"
POST_PATHS = (
    "/", "/preview-roles", "/discover-roles", "/optimize-resume-only", "/apply-optimized-resume", "/publication-target",
)


def make_handler(path, headers=(), body=b""):
    handler = object.__new__(web_setup.SetupHandler)
    handler.server = Mock(
        spec=web_setup.SetupServer, server_port=8765, setup_token=TOKEN,
        mutation_lock=Lock(), role_search_lock=Lock(), preview_generation=0, optimized_preview="",
        review_secret=b"synthetic offline review signing fixture",
    )
    handler.path = path
    handler.headers = Message()
    for key, value in headers:
        handler.headers[key] = value
    handler.request_version = "HTTP/1.1"
    handler.requestline = f"UNIT {path} HTTP/1.1"
    handler.command = "UNIT"
    handler.rfile = Mock(wraps=io.BytesIO(body))
    handler.wfile = io.BytesIO()
    return handler


def read_response(handler):
    head, _, body = handler.wfile.getvalue().partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    headers = {key.lower(): value.strip() for key, _, value in (line.partition(":") for line in lines[1:])}
    return int(lines[0].split()[1]), headers, body.decode("utf-8")


class WebStage1Tests(unittest.TestCase):
    def test_server_issues_one_distinct_token_per_start(self):
        with (
            patch.object(HTTPServer, "__init__") as init,
            patch.object(web_setup.secrets, "token_urlsafe", side_effect=["first", "second"]) as generate,
        ):
            first = web_setup.SetupServer(("127.0.0.1", 8765))
            second = web_setup.SetupServer(("127.0.0.1", 8765))
        self.assertIsInstance(first, ThreadingHTTPServer)
        self.assertIsNot(first.mutation_lock, second.mutation_lock)
        self.assertEqual((first.setup_token, second.setup_token), ("first", "second"))
        self.assertEqual(generate.call_count, 2)
        generate.assert_called_with(32)
        init.assert_called_with(("127.0.0.1", 8765), web_setup.SetupHandler)

    def test_invalid_bootstrap_never_renders_the_profile(self):
        cases = (
            ("/", HOST),
            ("/?token=wrong", HOST),
            ("/?token=%C3%A9", HOST),
            (f"/?token={TOKEN}&token=", HOST),
            (f"/?token={TOKEN}", "external.invalid:8765"),
            (f"/?token={TOKEN}", "localhost:9999"),
        )
        for path, host in cases:
            with self.subTest(path=path, host=host), patch.object(web_setup, "render_html") as render:
                handler = make_handler(path, [("Host", host), ("Accept-Language", "pt-BR,pt;q=0.9")])
                handler.do_GET()
                status, headers, body = read_response(handler)
                self.assertEqual(status, 403)
                self.assertEqual(headers["content-language"], "pt-BR")
                self.assertIn("Abra o link de configuração", body)
                self.assertNotIn(TOKEN, str(headers) + body)
                render.assert_not_called()

    def test_get_serves_script_nonce_and_protective_headers(self):
        handler = make_handler(f"/?token={TOKEN}", [("Host", "localhost:8765")])
        with (
            patch.object(web_setup.os.path, "exists", return_value=False),
            patch("sys.stderr", new_callable=io.StringIO) as log,
        ):
            handler.do_GET()
        status, headers, body = read_response(handler)
        self.assertEqual(status, 200)
        self.assertEqual(log.getvalue(), "")
        script = re.search(r'<script nonce="([\w-]+)">', body)
        if script is None:
            self.fail("Expected a script with a CSP nonce")
        nonce = script[1]
        csp = headers["content-security-policy"]
        self.assertIn(f"script-src 'nonce-{nonce}';", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("form-action 'none'", csp)
        self.assertEqual(headers["referrer-policy"], "no-referrer")
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertFalse(any(name.startswith("access-control-allow-") for name in headers))
        self.assertNotRegex(body, r"\son\w+=")
        self.assertIn(f"const SETUP_TOKEN={json.dumps(TOKEN)};", body)
        self.assertIn("headers:{'X-Setup-Token':SETUP_TOKEN}", body)
        for path in POST_PATHS:
            self.assertIn(f"setupPost('{path}'", body)

    def test_token_permission_hint_is_visible_and_available_when_switching_language(self):
        for locale, copy in web_setup.PROVISIONING_STRINGS.items():
            with self.subTest(locale=locale), patch.object(web_setup.os.path, "exists", return_value=False):
                body = web_setup.render_html(TOKEN, "test-nonce", locale)
                self.assertIn("Contents: Read and write", copy["pat_hint"])
                hint = web_setup.html.escape(copy["pat_hint"])
                self.assertIn(f'id="h-pat" data-i18n="pat_hint">{hint}</span>', body)
                self.assertIn('aria-describedby="h-pat"', body)
                for translation in web_setup.PROVISIONING_STRINGS.values():
                    for key in ("pat_label", "pat_hint"):
                        self.assertIn(f'"{key}": {json.dumps(translation[key])}', body)

    def test_linkedin_alert_shortcuts_are_localized_and_inert_until_populated(self):
        for locale, copy in web_setup.WIZARD_UI_STRINGS.items():
            with self.subTest(locale=locale), patch.object(web_setup.os.path, "exists", return_value=False):
                body = web_setup.render_html(TOKEN, "test-nonce", locale)
                for suffix in ("", "-saved"):
                    link = re.search(rf'<a id="linkedin-alert-link{suffix}"[^>]*>', body)
                    if link is None:
                        self.fail("Expected a LinkedIn alert shortcut")
                    self.assertIn('rel="noopener noreferrer"', link[0])
                    self.assertNotIn("href=", link[0])
                    self.assertIn(f'id="linkedin-alert{suffix}" hidden', body)
                    self.assertIn(f'id="linkedin-alert-roles-label{suffix}"', body)
                    self.assertIn(
                        f'id="linkedin-alert-roles{suffix}" aria-labelledby="linkedin-alert-roles-label{suffix}"', body
                    )
                for key in ("linkedin_alert_hint", "linkedin_alert_link", "linkedin_alert_roles_label"):
                    self.assertIn(f'data-i18n="{key}">{web_setup.html.escape(copy[key])}', body)

    def test_linkedin_shortcut_follows_role_results(self):
        with patch.object(web_setup.os.path, "exists", return_value=False):
            body = web_setup.render_html(TOKEN, "test-nonce", "pt-BR")
        search = body.index('id="btn-role-search"')
        results = body.index('<details id="role-search-results" hidden>')
        add = body.index('id="btn-role-add"')
        end = body.index('</details>', results)
        shortcut = body.index('<div id="linkedin-alert" hidden>')
        next_step = body.index('id="btn-n3"')
        self.assertEqual([search, results, add, end, shortcut, next_step],
                         sorted({search, results, add, end, shortcut, next_step}))
        self.assertIn('id="linkedin-alert-link" class="sec"', body)

    def test_publication_requires_opt_in_and_explains_risks_in_each_locale(self):
        for locale, copy in web_setup.WIZARD_UI_STRINGS.items():
            with self.subTest(locale=locale), patch.object(web_setup.os.path, "exists", return_value=False):
                body = web_setup.render_html(TOKEN, "test-nonce", locale)
                checkbox = re.search(r'<input id="run_now"[^>]+>', body)
                if checkbox is None:
                    self.fail("Expected the run-now checkbox")
                self.assertIn('aria-describedby="h-run"', checkbox[0])
                self.assertIn("disabled", checkbox[0])
                self.assertNotIn("checked", checkbox[0])
                self.assertRegex(body, r'<input id="publish_profile"[^>]+disabled>')
                for key in ("publication_help", "publication_warning", "publication_run_warning"):
                    self.assertIn(f'data-i18n="{key}">{web_setup.html.escape(copy[key])}', body)
                    self.assertIn(f'"{key}": {json.dumps(copy[key])}', body)
                self.assertIn("Contents: Read and write", copy["publication_help"])

    def test_all_posts_require_token_before_reading_body(self):
        with (
            patch.object(web_setup, "BytesParser") as parser,
            patch.object(web_setup, "push_secrets_and_trigger") as push,
        ):
            for path in POST_PATHS:
                with self.subTest(path=path):
                    handler = make_handler(path, [("Host", HOST)])
                    handler.do_POST()
                    self.assertEqual(read_response(handler)[0], 403)
                    handler.rfile.read.assert_not_called()
            parser.assert_not_called()
            push.assert_not_called()

    def test_inconsistent_post_metadata_is_rejected_before_body_read(self):
        handler = make_handler("/", [("Host", HOST), ("X-Setup-Token", TOKEN), ("Origin", "https://external.invalid")])
        with (
            patch.object(web_setup, "BytesParser") as parser,
            patch.object(web_setup, "push_secrets_and_trigger") as push,
        ):
            handler.do_POST()
        status, headers, body = read_response(handler)
        self.assertEqual(status, 403)
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertNotIn(TOKEN, body)
        handler.rfile.read.assert_not_called()
        parser.assert_not_called()
        push.assert_not_called()

    def test_post_authorization_metadata(self):
        cases: tuple[tuple[list[tuple[str, str]], bool], ...] = (
            ([], True),
            ([("Origin", ORIGIN), ("Sec-Fetch-Site", "same-origin")], True),
            ([("Sec-Fetch-Site", "none")], True),
            ([("Origin", "http://localhost:8765")], False),
            ([("Origin", "https://external.invalid")], False),
            ([("Origin", ORIGIN), ("Origin", ORIGIN)], False),
            ([("Sec-Fetch-Site", "cross-site")], False),
            ([("Sec-Fetch-Site", "same-site")], False),
            ([("X-Setup-Token", TOKEN)], False),
            ([("Host", HOST)], False),
        )
        for extra, expected in cases:
            with self.subTest(extra=extra):
                handler = make_handler("/", [("Host", HOST), ("X-Setup-Token", TOKEN), *extra])
                self.assertIs(web_setup._authorized(handler), expected)
        for invalid_token in ("", "wrong", "été"):
            handler = make_handler("/", [("Host", HOST), ("X-Setup-Token", invalid_token)])
            self.assertFalse(web_setup._authorized(handler))

    def test_preflight_has_no_cors_approval(self):
        handler = make_handler("/", [("Host", HOST), ("Access-Control-Request-Method", "POST")])
        handler.do_OPTIONS()
        status, headers, _ = read_response(handler)
        self.assertEqual(status, 405)
        self.assertFalse(any(name.startswith("access-control-allow-") for name in headers))

    def test_same_origin_save_only_provisions_with_an_explicit_pat(self):
        pat = "github_pat_mock_fixture"
        secrets = {"TELEGRAM_TOKEN": "mock-bot", "TELEGRAM_CHAT_ID": "123", "GEMINI_API_KEY": "mock-key"}
        result = {"secrets_saved": True, "failed_secrets": {}, "triggered": [], "failed_workflows": []}
        for token in ("", pat):
            with self.subTest(provisioning=bool(token)), ExitStack() as stack:
                fields = {
                    "titles": "Support Engineer",
                    "cred_id": secrets["TELEGRAM_TOKEN"],
                    "cred_secret": secrets["TELEGRAM_CHAT_ID"],
                    "gemini_key": secrets["GEMINI_API_KEY"],
                    "gemini_opt_in": "1",
                    "github_pat": token,
                    "run_now": "1",
                }
                body = b"".join(
                    f'--form\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                    for key, value in fields.items()
                ) + b"--form--\r\n"
                handler = make_handler(
                    "/",
                    [
                        ("Host", HOST),
                        ("Origin", ORIGIN),
                        ("Sec-Fetch-Site", "same-origin"),
                        ("X-Setup-Token", TOKEN),
                        ("Content-Type", "multipart/form-data; boundary=form"),
                        ("Content-Length", str(len(body))),
                    ],
                    body,
                )
                verify = stack.enter_context(patch.object(web_setup, "verify_private_repo_guard", return_value=True))
                stack.enter_context(patch.object(web_setup.os.path, "exists", return_value=False))
                files = stack.enter_context(patch.object(web_setup, "write_resume_text"))
                for name in ("update_schedule_cron", "toggle_audit_schedule", "test_telegram"):
                    stack.enter_context(patch.object(web_setup, name))
                spawn = stack.enter_context(patch.object(subprocess, "Popen"))
                push = stack.enter_context(patch.object(web_setup, "push_secrets_and_trigger", return_value=result))
                handler.do_POST()

                status, _, text = read_response(handler)
                self.assertEqual(status, 200)
                files.assert_called_once()
                path, profile = files.call_args.args
                self.assertEqual(path, Path("user_profile.json"))
                self.assertEqual(json.loads(profile)["target_titles"], ["support engineer"])
                self.assertIs(json.loads(profile)["gemini_opt_in"], True)
                self.assertNotIn(pat, profile + text)
                spawn.assert_not_called()
                handler.rfile.read.assert_called_once_with(len(body))
                if token:
                    verify.assert_called_once_with(pat)
                    push.assert_called_once_with(secrets, [], token=pat)
                    self.assertIn("No workflows dispatched because profile publication was not confirmed.", text)
                else:
                    verify.assert_not_called()
                    push.assert_not_called()
                    self.assertIn("configure secrets manually", text)


class StaticScheduleTests(unittest.TestCase):
    def test_browser_profiles_and_workflows_share_fixed_utc_cadence(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node.js is required to exercise the browser schedule modules")
            return
        script = """
import assert from 'node:assert/strict';
import {makeProfile} from './docs/profile-data.mjs';
import {updateJobCron} from './docs/github-publication.mjs';
const workflow = `on:
  schedule:
    - cron: '17 12 * * *' # preserve
  workflow_dispatch:
jobs:
  scan: {}
`;
for (const [schedule, cron] of [['4x', '17 0,6,12,18 * * *'], ['12x', '17 */2 * * *']]) {
  const profile = makeProfile({schedule, utcOffset: 5.5});
  assert.equal(profile.frequency, schedule);
  assert.equal(profile.schedule, schedule);
  assert.equal(profile.utc_offset, 5.5);
  assert.equal(updateJobCron(workflow, profile.schedule), workflow.replace('17 12 * * *', cron));
}
for (const schedule of ['weekly', '24x']) {
  assert.throws(() => makeProfile({schedule}), /Unsupported scan frequency/);
  assert.throws(() => updateJobCron(workflow, schedule), /scheduleUnavailable/);
}
"""
        # Only the discovered Node binary and a hard-coded synthetic test are used, without a shell.
        result = subprocess.run(  # noqa: S603
            [node, "--input-type=module", "-"], input=script,
            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=10, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(os.environ.get("RUN_A11Y") == "1", "requires opt-in Chromium and axe-core")
class StaticThemeBrowserTests(unittest.TestCase):
    def test_theme_follows_system_and_persists_localized_overrides(self) -> None:
        from playwright.sync_api import expect, sync_playwright

        origin = "https://theme-test.invalid/"
        docs = Path(__file__).resolve().parents[1] / "docs"
        key = "ai_job_radar_theme"
        if TYPE_CHECKING:
            from playwright.sync_api import Page, Route

        def serve(route: "Route") -> None:
            url = route.request.url
            if not url.startswith(origin):
                route.abort()
                return
            path = (docs / url.removeprefix(origin)).resolve()
            types = {".html": "text/html", ".mjs": "text/javascript", ".css": "text/css"}
            if path.is_relative_to(docs) and path.suffix in types and path.is_file():
                route.fulfill(path=path, content_type=types[path.suffix])
            else:
                route.fulfill(status=404)

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                def set_theme(target_page: "Page", mode: str) -> None:
                    btn = target_page.locator("#theme")
                    for _ in range(3):
                        if btn.get_attribute("data-theme-value") == mode:
                            return
                        btn.click()
                    self.assertEqual(btn.get_attribute("data-theme-value"), mode)

                context = browser.new_context(viewport={"width": 375, "height": 812}, color_scheme="dark",
                                              service_workers="block", locale="en-US")
                context.route("**/*", serve)
                page = context.new_page()
                page.set_default_timeout(2000)
                page.goto(origin + "index.html")
                theme = page.locator("#theme")
                root = page.locator("html")
                expect(theme).to_have_attribute("data-theme-value", "auto", timeout=2000)
                expect(root).to_have_css("color-scheme", "dark")
                dark = page.locator("body").evaluate("el => getComputedStyle(el).backgroundColor")
                page.locator("#locale").press("Tab")
                expect(theme).to_be_focused()
                expect(theme).to_have_css("outline-style", "solid")
                theme.click()
                expect(theme).to_have_attribute("data-theme-value", "light")
                expect(root).to_have_css("color-scheme", "light")
                expect(page.locator("body")).not_to_have_css("background-color", dark)
                self.assertEqual(page.evaluate("() => Object.entries(localStorage)"), [[key, "light"]])
                page.reload()
                expect(theme).to_have_attribute("data-theme-value", "light")
                page.locator("#browser-wizard").click()
                expect(theme).to_have_attribute("data-theme-value", "light")
                expect(root).to_have_css("color-scheme", "light")
                axe = Path(__file__).with_name("vendor") / "axe-4.11.1.min.js"
                for name in ("profile.html", "index.html"):
                    page.goto(origin + name)
                    initial = page.locator("body").evaluate("el => getComputedStyle(el).backgroundColor")
                    for locale, label_prefix in (
                        ("en-US", "Theme:"),
                        ("pt-BR", "Tema:"),
                        ("es-MX", "Tema:"),
                    ):
                        with self.subTest(page=name, locale=locale):
                            page.locator("#locale").select_option(locale)
                            self.assertTrue((theme.get_attribute("aria-label") or "").startswith(label_prefix))
                            if name == 'profile.html':
                                labels = {
                                    'en-US': ('Scan frequency', 'Time zone (fixed UTC offset)', 'Four times daily'),
                                    'pt-BR': ('Frequência da busca', 'Fuso horário (offset fixo em relação ao UTC)',
                                              'Quatro vezes por dia'),
                                    'es-MX': ('Frecuencia de búsqueda', 'Zona horaria (desfase fijo respecto a UTC)',
                                              'Cuatro veces al día'),
                                }[locale]
                                expect(page.get_by_label(labels[0], exact=True)).to_have_attribute('id', 'schedule')
                                expect(page.get_by_label(labels[1], exact=True)).to_have_attribute('id', 'utc-offset')
                                expect(page.locator('#schedule option[value="4x"]')).to_have_text(labels[2])
                            for mode in ("light", "dark"):
                                set_theme(page, mode)
                                expect(root).to_have_css("color-scheme", mode)
                                self.assertEqual(page.evaluate("window.innerWidth"), 375)
                                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 375)
                                box = theme.bounding_box()
                                if box is None:
                                    self.fail("Theme toggle button is not visible")
                                self.assertGreaterEqual(min(box["width"], box["height"]), 34)
                    expect(page.locator("body")).not_to_have_css("background-color", initial)
                    for mode in ("light", "dark"):
                        set_theme(page, mode)
                        # DevTools evaluation keeps the production CSP in place.
                        page.evaluate(axe.read_text(encoding="utf-8"))
                        selectors = ['#theme']
                        selectors += ['#review-title', '#schedule', '#utc-offset'] if name == 'profile.html' else [
                            '#browser-wizard', '#try-demo',
                        ]
                        violations = page.evaluate("""async selectors => (await axe.run(selectors, {
                          runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']}
                        })).violations.map(v => v.id)""", selectors)
                        self.assertEqual(violations, [], (name, mode))
                    set_theme(page, "auto")
                    expect(root).to_have_css("color-scheme", "dark")
                    page.emulate_media(color_scheme="light")
                    expect(root).to_have_css("color-scheme", "light")
                    page.emulate_media(color_scheme="dark")
                    set_theme(page, "light")
                    expect(root).to_have_css("color-scheme", "light")
                    page.emulate_media(color_scheme="light")
                    page.emulate_media(color_scheme="dark")
                    expect(root).to_have_css("color-scheme", "light")

                    page.evaluate("key => localStorage.setItem(key, '__proto__')", key)
                    page.reload()
                    expect(theme).to_have_attribute("data-theme-value", "auto")
                    expect(root).to_have_css("color-scheme", "dark")
                    set_theme(page, "light")

                blocked = context.new_page()
                blocked.add_init_script("""Object.defineProperty(window, 'localStorage', {
                  get() { throw new DOMException('Storage denied', 'SecurityError'); }
                })""")
                for name in ("index.html", "profile.html"):
                    blocked.goto(origin + name)
                    expect(blocked.locator("#theme")).to_have_attribute("data-theme-value", "auto")
                    blocked.locator("#theme").click()
                    expect(blocked.locator("#theme")).to_have_attribute("data-theme-value", "light")
                    expect(blocked.locator("html")).to_have_css("color-scheme", "light")
            finally:
                browser.close()
