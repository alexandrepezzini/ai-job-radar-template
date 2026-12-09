import io
import json
import re
import subprocess
import unittest
from pathlib import Path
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
        results = body.index('<section id="role-search-results" hidden>')
        add = body.index('id="btn-role-add"')
        end = body.index('</section>', results)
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
