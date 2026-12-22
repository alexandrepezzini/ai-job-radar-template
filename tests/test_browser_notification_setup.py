"""Offline browser contract for optional notification provisioning and first scan."""

import base64
import json
import os
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple
from urllib.parse import unquote, urlsplit

if TYPE_CHECKING:
    from playwright.sync_api import Page, Route

DOCS = Path(__file__).resolve().parents[1] / "docs"
ORIGIN = "https://notification-test.invalid"
REPO = "example-user/private-radar"
API_ORIGIN = "https://api.github.com"
REPO_PATH = f"/repos/{REPO}"
BRANCH = "radar/setup"
KEY_PATH = "/actions/secrets/public-key"
ACTIONS_PREFIX = "/actions/secrets/"
DISPATCH = "/actions/workflows/job_monitor.yml/dispatches"
RUN_ID = 456
RUN_PATH = f"/actions/runs/{RUN_ID}"
CREDENTIAL_FIELDS = {
    "telegram": ("#telegram-token", "#telegram-chat-id"),
    "email": ("#gmail-email", "#gmail-app-password"),
}
TELEGRAM_FIXTURE = ("123456789:FAKE_not_a_real_bot_credential_123456", "-1009876543210")
GMAIL_FIXTURE = ("fixture@gmail.com", "uvwx yzab cdef ghij")


class GitHubCall(NamedTuple):
    method: str
    path: str
    body: str


class BrowserNotificationMarkupTests(unittest.TestCase):
    def test_setup_exposes_separate_actions_and_status(self) -> None:
        from bs4 import BeautifulSoup

        page = BeautifulSoup((DOCS / "profile.html").read_text(encoding="utf-8"), "html.parser")
        for fields in CREDENTIAL_FIELDS.values():
            for field in fields:
                with self.subTest(field=field):
                    self.assertEqual(len(page.select(f'{field}[type="password"][autocomplete="off"]')), 1)
        for selector in ("#save-secrets", "#run-first-scan"):
            with self.subTest(selector=selector):
                self.assertEqual(len(page.select(f"button{selector}[disabled]")), 1)
        self.assertIsNotNone(page.select_one('#publication-status > [role="status"]'))


@unittest.skipUnless(os.environ.get("RUN_A11Y") == "1", "requires opt-in Chromium")
class NotificationBrowserFixture(unittest.TestCase):
    def setUp(self) -> None:
        from nacl.public import PrivateKey, SealedBox
        from playwright.sync_api import sync_playwright

        self.private = True
        self.rejected_name = ""
        self.return_run_details = False
        self.key = PrivateKey.generate()
        self.decrypt = SealedBox(self.key).decrypt
        self.calls: list[GitHubCall] = []
        self.unexpected: list[tuple[str, str]] = []
        self.page_errors: list[str] = []
        self.credential = "synthetic-github-credential"
        self.head, self.tree, self.new_tree, self.commit = (letter * 40 for letter in "abcd")
        self.channel_commit, self.channel_tree = (letter * 40 for letter in "ef")
        self.current = self.head
        self.pending_commit = self.commit
        self.advance_on_ref_update = False

        pw = self.enterContext(sync_playwright())
        browser = pw.chromium.launch(args=["--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND"])
        self.addCleanup(browser.close)
        context = browser.new_context(locale="en-US", viewport={"width": 375, "height": 900}, service_workers="block")
        context.route("**/*", self.route)
        self.addCleanup(lambda: self.assertEqual(self.unexpected, []))
        self.addCleanup(lambda: self.assertEqual(self.page_errors, []))
        self.page: Page = context.new_page()
        self.page.set_default_timeout(4000)
        self.page.on("pageerror", lambda error: self.page_errors.append(str(error)))
        self.page.goto(f"{ORIGIN}/profile.html")

    def go_to_step(self, step: int) -> None:
        from playwright.sync_api import expect

        button = self.page.locator(f'#setup-stepper [data-step="{step}"]')
        button.click()
        expect(button).to_have_attribute("aria-current", "step")

    def open_publication(self) -> None:
        self.go_to_step(3)
        publication = self.page.locator("#publication")
        if publication.get_attribute("open") is None:
            publication.locator("summary").click()

    def route(self, route: "Route") -> None:
        request = route.request
        url = urlsplit(request.url)
        origin = f"{url.scheme}://{url.netloc}"
        if origin == ORIGIN and request.method == "GET" and not url.query:
            asset = (DOCS / unquote(url.path).lstrip("/")).resolve()
            types = {".html": "text/html", ".mjs": "text/javascript", ".js": "text/javascript", ".css": "text/css"}
            if asset.is_relative_to(DOCS) and asset.is_file() and asset.suffix in types:
                route.fulfill(path=asset, content_type=types[asset.suffix])
                return
        elif origin == 'https://generativelanguage.googleapis.com':
            headers = {
                'access-control-allow-origin': ORIGIN,
                'access-control-allow-methods': 'GET, POST, OPTIONS',
                'access-control-allow-headers': 'content-type, x-goog-api-key',
            }
            if request.method == 'OPTIONS':
                route.fulfill(status=204, headers=headers)
            elif (
                request.method == 'POST'
                and url.path.startswith('/v1beta/models/')
                and url.path.endswith(':generateContent')
                and request.headers.get('x-goog-api-key') == 'synthetic-gemini-key'
            ):
                route.fulfill(status=503, headers=headers)
            elif request.method == 'GET' and request.headers.get('x-goog-api-key') == 'synthetic-gemini-key':
                route.fulfill(status=503, headers=headers)
            else:
                self.unexpected.append((request.method, url.path))
                route.abort()
            return
        elif origin == API_ORIGIN and not url.query and (url.path == REPO_PATH or url.path.startswith(REPO_PATH + "/")):
            path = unquote(url.path[len(REPO_PATH):])
            headers = {"access-control-allow-origin": ORIGIN}
            if request.method == "OPTIONS":
                route.fulfill(status=204, headers={
                    **headers, "access-control-allow-methods": "GET, POST, PATCH, PUT",
                    "access-control-allow-headers": "accept, authorization, content-type, x-github-api-version",
                })
                return
            self.calls.append(GitHubCall(request.method, path, request.post_data or ""))
            reply = self.github_reply(request.method, path)
            if reply is not None and request.headers.get("authorization") == f"Bearer {self.credential}":
                status, payload = reply
                route.fulfill(status=status, headers=headers, json=payload)
                return
        self.unexpected.append((request.method, request.url))
        route.abort()

    def github_reply(self, method: str, path: str) -> tuple[int, dict[str, object] | None] | None:
        match method, path:
            case "GET", "":
                return 200, {"private": self.private, "visibility": "private" if self.private else "public",
                             "default_branch": BRANCH, "id": 123, "full_name": REPO}
            case "GET", ref if ref == f"/git/ref/heads/{BRANCH}":
                return 200, self.git_ref()
            case "GET", commit if commit == f"/git/commits/{self.head}":
                return 200, {"sha": self.head, "tree": {"sha": self.tree}}
            case "GET", commit if commit == f"/git/commits/{self.commit}":
                return 200, {"sha": self.commit, "tree": {"sha": self.new_tree}}
            case "POST", "/git/trees":
                return 201, {"sha": self.new_tree if self.current == self.head else self.channel_tree}
            case "POST", "/git/commits":
                self.pending_commit = self.commit if self.current == self.head else self.channel_commit
                return 201, {"sha": self.pending_commit}
            case "PATCH", ref if ref == f"/git/refs/heads/{BRANCH}":
                if self.advance_on_ref_update:
                    self.current = "0" * 40
                    if json.loads(self.calls[-1].body).get("force") is False:
                        return 422, None
                self.current = self.pending_commit
                return 200, self.git_ref()
            case "GET", key if key == KEY_PATH:
                return 200, {"key_id": "fixture-key", "key": base64.b64encode(bytes(self.key.public_key)).decode()}
            case "PUT", secret if secret.startswith(ACTIONS_PREFIX):
                if secret.removeprefix(ACTIONS_PREFIX) == self.rejected_name:
                    return 403, {"message": "Synthetic denial"}
                return 204, None
            case "POST", dispatch if dispatch == DISPATCH:
                if self.return_run_details:
                    return 200, {"workflow_run_id": RUN_ID, "run_url": "https://untrusted.invalid/run"}
                return 204, None
            case "GET", run if run == RUN_PATH and self.return_run_details:
                return 200, {
                    "id": RUN_ID, "repository": {"id": 123, "private": True, "full_name": REPO},
                    "event": "workflow_dispatch", "head_branch": BRANCH, "head_sha": self.current,
                    "path": ".github/workflows/job_monitor.yml", "status": "completed", "conclusion": "success",
                }
        return None

    def git_ref(self) -> dict[str, object]:
        return {"ref": f"refs/heads/{BRANCH}", "object": {"type": "commit", "sha": self.current}}

    def verify_destination(self, repo: str = REPO) -> None:
        self.page.locator("#github-repo").fill(repo)
        self.page.locator("#github-token").fill(self.credential)
        self.page.locator("#verify-repo").click()

    def extract_resume(self) -> None:
        from playwright.sync_api import expect

        self.page.locator("#resume").set_input_files({
            "name": "fixture.txt", "mimeType": "text/plain", "buffer": b"Support Engineer | Updated runbooks.",
        })
        self.page.locator("#extract").click()
        expect(self.page.locator("#status")).to_have_text("Text is ready to review.")
        expect(self.page.locator('#setup-stepper [data-step="2"]')).to_have_attribute("aria-current", "step")

    def publish_profile(self, channel: str) -> None:
        from playwright.sync_api import expect

        self.extract_resume()
        self.page.locator("#titles").fill("Support Engineer")
        self.go_to_step(4)
        expect(self.page.locator("#channel")).to_have_value("none")
        if channel != "none":
            self.page.locator("#channel").select_option(channel)
        self.open_publication()
        self.page.locator("#confirmed").check()
        self.verify_destination()
        expect(self.page.locator("#verified-destination")).to_contain_text(f"{REPO} ({BRANCH})")
        self.page.locator("#publish-consent").check()
        expect(self.page.locator('#github-token')).to_have_value('')
        self.page.locator("#publish").click()
        expect(self.page.locator("#publication-status")).to_contain_text("published in one commit")
        expect(self.page.locator("#github-token")).to_have_value("")
        tree = next(json.loads(call.body)["tree"] for call in self.calls if call.path == "/git/trees")
        self.assertEqual([entry["path"] for entry in tree], ["user_profile.json", "sanitized_resume.md"])
        self.assertEqual(json.loads(tree[0]["content"])["notification_channel"], channel)
        self.assertEqual(self.writes(self.calls), [
            ("POST", "/git/trees"), ("POST", "/git/commits"), ("PATCH", f"/git/refs/heads/{BRANCH}"),
        ])
        self.assertFalse(any(call.path.startswith("/actions/") for call in self.calls))
        self.go_to_step(4)

    def save_secrets(self, channel: str, values: tuple[str, str]) -> None:
        from playwright.sync_api import expect

        for selector, value in zip(CREDENTIAL_FIELDS[channel], values, strict=True):
            self.page.locator(selector).fill(value)
        expect(self.page.locator('#secrets-github-token')).to_have_value('')
        expect(self.page.locator("#save-secrets")).to_be_disabled()
        self.page.locator("#secrets-consent").check()
        self.page.locator("#save-secrets").click()

    def assert_cleared(self, *selectors: str) -> None:
        from playwright.sync_api import expect

        for selector in selectors:
            expect(self.page.locator(selector)).to_have_value("")

    @staticmethod
    def writes(calls: list[GitHubCall]) -> list[tuple[str, str]]:
        return [(call.method, call.path) for call in calls if call.method != "GET"]

    def assert_encrypted(self, calls: list[GitHubCall], expected: dict[str, str]) -> None:
        key_fetch = next(index for index, call in enumerate(calls) if call[:2] == ("GET", KEY_PATH))
        self.assertIn(GitHubCall("GET", "", ""), calls[:key_fetch], "must recheck privacy before getting the key")
        puts = [(index, call) for index, call in enumerate(calls) if call.method == "PUT"]
        self.assertCountEqual([call[:2] for _, call in puts], [("PUT", ACTIONS_PREFIX + name) for name in expected])
        for index, call in puts:
            self.assertGreater(index, key_fetch)
            body = json.loads(call.body)
            self.assertEqual(set(body), {"key_id", "encrypted_value"})
            self.assertEqual(body["key_id"], "fixture-key")
            ciphertext = base64.b64decode(body["encrypted_value"], validate=True)
            self.assertEqual(self.decrypt(ciphertext).decode(), expected[call.path.removeprefix(ACTIONS_PREFIX)])
        for call in calls:
            self.assertNotIn(self.credential, call.body)
            for plaintext in expected.values():
                self.assertNotIn(plaintext, call.body)


class BrowserNotificationSetupTests(NotificationBrowserFixture):
    def test_public_template_and_public_repo_cannot_unlock_provisioning(self) -> None:
        from playwright.sync_api import expect

        self.open_publication()
        self.verify_destination("AlexandrePezzini/AI-Job-Radar-Template")
        expect(self.page.locator("#publication-status")).to_contain_text("public template is not allowed")
        self.assertEqual(self.calls, [])
        self.private = False
        self.verify_destination()
        expect(self.page.locator("#publication-status")).to_contain_text("Publication is blocked")
        expect(self.page.locator("#publish")).to_be_disabled()
        expect(self.page.locator("#save-secrets")).to_be_disabled()
        expect(self.page.locator("#run-first-scan")).to_be_disabled()
        expect(self.page.locator("#github-token")).to_have_value("")
        self.assertEqual(self.calls, [GitHubCall("GET", "", "")])

    def test_repo_that_becomes_public_after_publish_cannot_save_secrets(self) -> None:
        from playwright.sync_api import expect

        self.publish_profile("telegram")
        start = len(self.calls)
        self.private = False
        self.save_secrets("telegram", TELEGRAM_FIXTURE)
        expect(self.page.locator("#publication-status")).to_contain_text("private destination")
        self.assert_cleared(*CREDENTIAL_FIELDS["telegram"], "#secrets-github-token")
        expect(self.page.locator("#run-first-scan")).to_be_disabled()
        self.assertEqual(self.calls[start:], [GitHubCall("GET", "", "")])

    def test_gmail_partial_save_blocks_first_scan(self) -> None:
        from playwright.sync_api import expect

        self.publish_profile("email")
        start = len(self.calls)
        self.rejected_name = "GMAIL_APP_PASSWORD"
        self.save_secrets("email", GMAIL_FIXTURE)
        expect(self.page.locator("#publication-status")).to_contain_text("The first scan is blocked")
        self.assert_cleared(*CREDENTIAL_FIELDS["email"], "#secrets-github-token")
        expect(self.page.locator("#run-first-scan")).to_be_disabled()
        calls = self.calls[start:]
        expected = {"GMAIL_USER": GMAIL_FIXTURE[0], "GMAIL_APP_PASSWORD": GMAIL_FIXTURE[1].replace(" ", "")}
        self.assert_encrypted(calls, expected)
        for call in calls:
            self.assertNotIn(GMAIL_FIXTURE[1], call.body)

    def test_gemini_key_is_sealed_only_after_opt_in(self) -> None:
        from playwright.sync_api import expect

        self.publish_profile('telegram')
        self.go_to_step(2)
        self.page.locator('#gemini summary').click()
        self.page.locator('#gemini-key').fill('synthetic-gemini-key')
        self.page.locator('#gemini-consent').check()
        self.page.locator('#gemini-generate').click()
        expect(self.page.locator('#gemini-status')).to_contain_text('temporarily unavailable')
        expect(self.page.locator('#gemini-key')).to_have_value('')
        self.go_to_step(4)
        opt_in = self.page.locator('#save-gemini-key')
        expect(opt_in).not_to_be_checked()
        opt_in.check()
        expect(self.page.locator('#setup-gemini-key')).to_be_hidden()
        start = len(self.calls)
        self.save_secrets('telegram', TELEGRAM_FIXTURE)
        expect(self.page.locator('#publication-status')).to_contain_text('No scan has been started.')
        self.assert_encrypted(self.calls[start:], {
            'TELEGRAM_TOKEN': TELEGRAM_FIXTURE[0], 'TELEGRAM_CHAT_ID': TELEGRAM_FIXTURE[1],
            'GEMINI_API_KEY': 'synthetic-gemini-key',
        })

    def test_alerts_step_accepts_gemini_key_without_sending_a_draft(self) -> None:
        from playwright.sync_api import expect

        self.publish_profile('email')
        self.page.locator('#save-gemini-key').check()
        fallback = self.page.locator('#setup-gemini-key')
        expect(fallback).to_be_visible()
        self.page.locator('#secrets-consent').check()
        start = len(self.calls)
        self.page.locator('#save-secrets').click()
        expect(self.page.locator('#publication-status')).to_contain_text('Enter a Gemini API key')
        self.assertEqual(self.calls[start:], [])
        expect(fallback).to_be_focused()
        axe = (DOCS.parent / 'tests/vendor/axe-4.11.1.min.js').read_text()
        self.page.evaluate(axe)
        for theme in ('light', 'dark'):
            theme_btn = self.page.locator('#theme')
            for _ in range(3):
                if theme_btn.get_attribute('data-theme-value') == theme:
                    break
                theme_btn.click()
            self.assertEqual(theme_btn.get_attribute('data-theme-value'), theme)
            self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
            violations = self.page.evaluate("""async () => (await axe.run('#notification-secrets', {
              runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']}
            })).violations.map(item => item.id)""")
            self.assertEqual(violations, [])
        fallback.fill('synthetic-fallback-key')
        for selector, value in zip(CREDENTIAL_FIELDS['email'], GMAIL_FIXTURE, strict=True):
            self.page.locator(selector).fill(value)
        self.page.locator('#save-secrets').click()
        expect(self.page.locator('#publication-status')).to_contain_text('No scan has been started.')
        self.assert_cleared('#setup-gemini-key')
        self.assert_encrypted(self.calls[start:], {
            'GMAIL_USER': GMAIL_FIXTURE[0], 'GMAIL_APP_PASSWORD': GMAIL_FIXTURE[1].replace(' ', ''),
            'GEMINI_API_KEY': 'synthetic-fallback-key',
        })

    def test_session_clear_and_navigation_preserve_or_clear_tokens(self) -> None:
        from playwright.sync_api import expect

        self.extract_resume()
        self.page.locator('#gemini summary').click()
        self.open_publication()
        self.page.locator('#github-repo').fill(REPO)
        # Explicit Clear removes both DOM inputs and sessionStorage keys so Verify requires a fresh token.
        self.go_to_step(2)
        self.page.locator('#gemini-key').fill('synthetic-gemini-key')
        expect(self.page.locator('#gemini-session-status')).to_contain_text('Gemini key available')
        expect(self.page.locator('#gemini-controls + #gemini-status + #gemini-session')).to_be_visible()
        self.go_to_step(3)
        self.page.locator('#github-token').fill(self.credential)
        self.page.locator('#clear-session-tokens').click()
        expect(self.page.locator('#github-token')).to_have_value('')
        expect(self.page.locator('#gemini-key')).to_have_value('')
        expect(self.page.locator('#gemini-consent')).to_be_disabled()
        expect(self.page.locator('#session-token-status')).to_be_empty()
        self.assertEqual(self.page.evaluate('() => [localStorage.length, sessionStorage.length]'), [0, 0])
        verify = self.page.locator('#verify-repo')
        verify.scroll_into_view_if_needed()
        bounds = verify.bounding_box()
        if bounds is None:
            self.fail('Verify is not visible after clear')
        # Keep pointer coordinates fixed across down/up, as with a real mouse.
        self.page.mouse.move(bounds['x'] + bounds['width'] / 2, bounds['y'] + bounds['height'] / 2)
        self.page.mouse.down()
        self.assertEqual(verify.bounding_box(), bounds, 'Verify shifted during the click after clear')
        self.page.mouse.up()
        expect(self.page.locator('#publication-status')).to_contain_text('token')
        # Same-tab pagehide/beforeunload clear volatile inputs while preserving sessionStorage for cross-page reuse.
        for event in ('pagehide', 'beforeunload'):
            self.go_to_step(2)
            self.page.locator('#gemini-key').fill('synthetic-gemini-key')
            self.go_to_step(3)
            self.page.locator('#github-token').fill(self.credential)
            self.page.evaluate('(event) => window.dispatchEvent(new Event(event))', event)
            expect(self.page.locator('#github-token')).to_have_value('')
            expect(self.page.locator('#gemini-key')).to_have_value('')
            self.assertEqual(
                self.page.evaluate("() => sessionStorage.getItem('ai-job-radar:session-key:gemini')"),
                'synthetic-gemini-key',
            )
            self.assertEqual(
                self.page.evaluate("() => sessionStorage.getItem('ai-job-radar:session-key:github')"),
                self.credential,
            )
            self.assertEqual(self.page.evaluate('() => localStorage.length'), 0)
        self.assertEqual(self.calls, [])

    def test_changing_channel_after_publication_keeps_review_and_blocks_scan_until_saved(self) -> None:
        from playwright.sync_api import expect

        self.publish_profile("none")
        start = len(self.calls)
        self.page.locator("#channel").select_option("telegram")
        expect(self.page.locator("#telegram-secrets")).to_be_visible()
        expect(self.page.locator("#confirmed")).to_be_checked()
        expect(self.page.locator("#run-first-scan")).to_be_disabled()
        self.assertEqual(self.calls[start:], [])

    def test_channel_switch_partial_save_keeps_published_profile_unchanged(self) -> None:
        from playwright.sync_api import expect

        self.publish_profile("none")
        self.page.locator("#channel").select_option("telegram")
        start = len(self.calls)
        self.rejected_name = "TELEGRAM_CHAT_ID"
        self.save_secrets("telegram", TELEGRAM_FIXTURE)
        expect(self.page.locator("#publication-status")).to_contain_text("The first scan is blocked")
        expect(self.page.locator("#run-first-scan")).to_be_disabled()
        self.assert_cleared(*CREDENTIAL_FIELDS["telegram"])
        self.assertEqual(self.current, self.commit)
        self.assertEqual(self.writes(self.calls[start:]), [
            ("PUT", ACTIONS_PREFIX + "TELEGRAM_TOKEN"), ("PUT", ACTIONS_PREFIX + "TELEGRAM_CHAT_ID"),
        ])

    def test_changed_head_blocks_channel_switch_before_any_write(self) -> None:
        from playwright.sync_api import expect

        self.publish_profile("none")
        self.page.locator("#channel").select_option("telegram")
        start = len(self.calls)
        self.current = "0" * 40
        self.save_secrets("telegram", TELEGRAM_FIXTURE)
        expect(self.page.locator("#publication-status")).to_contain_text("published revision could not be confirmed")
        expect(self.page.locator("#run-first-scan")).to_be_disabled()
        self.assert_cleared(*CREDENTIAL_FIELDS["telegram"])
        self.assertEqual(self.calls[start:], [GitHubCall("GET", "", ""),
                                              GitHubCall("GET", f"/git/ref/heads/{BRANCH}", "")])

    def test_branch_advance_during_ref_update_keeps_scan_blocked(self) -> None:
        from playwright.sync_api import expect

        self.publish_profile("none")
        self.page.locator("#channel").select_option("telegram")
        self.advance_on_ref_update = True
        start = len(self.calls)
        self.save_secrets("telegram", TELEGRAM_FIXTURE)
        expect(self.page.locator("#publication-status")).to_contain_text("did not confirm the full save")
        expect(self.page.locator("#run-first-scan")).to_be_disabled()
        self.assertEqual(self.current, "0" * 40)
        ref = next(call for call in self.calls[start:] if call.method == "PATCH")
        self.assertEqual(json.loads(ref.body), {"sha": self.channel_commit, "force": False})

    def test_telegram_save_does_not_dispatch_until_first_scan_clicked(self) -> None:
        from playwright.sync_api import expect

        self.publish_profile("telegram")
        expect(self.page.locator("#run-first-scan")).to_be_disabled()
        start = len(self.calls)
        self.save_secrets("telegram", TELEGRAM_FIXTURE)
        expect(self.page.locator("#publication-status")).to_contain_text("No scan has been started.")
        self.assert_cleared(*CREDENTIAL_FIELDS["telegram"], "#secrets-github-token")
        saved = self.calls[start:]
        expected = dict(zip(("TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID"), TELEGRAM_FIXTURE, strict=True))
        self.assert_encrypted(saved, expected)

        self.go_to_step(5)
        start = len(self.calls)
        scan_token = self.page.locator('#scan-github-token')
        expect(scan_token).to_be_hidden()
        expect(scan_token).to_have_value('')
        scan_step = self.page.locator('#first-scan')
        expect(scan_step.get_by_text('Using active session GitHub token (this tab only)')).to_be_visible()
        scan_step.get_by_role('button', name='Change token').click()
        expect(scan_token).to_be_focused()
        scan_token.fill(self.credential)
        self.page.locator("#run-first-scan").click()
        expect(self.page.locator("#publication-status")).to_contain_text("GitHub accepted the first scan request.")
        self.assert_cleared("#scan-github-token")
        scan = self.calls[start:]
        dispatch_index = next(index for index, call in enumerate(scan) if call.path == DISPATCH)
        self.assertIn(GitHubCall("GET", "", ""), scan[:dispatch_index], "must recheck privacy before dispatch")
        self.assertEqual(self.writes(scan), [("POST", DISPATCH)], "first scan dispatches only Job Monitor")
        self.assertEqual(json.loads(scan[dispatch_index].body), {"ref": BRANCH})

    def assert_viewer_only_scan(self, *, tracked: bool) -> None:
        from playwright.sync_api import expect

        self.return_run_details = tracked
        self.publish_profile("none")
        expect(self.page.locator("#telegram-secrets")).to_be_hidden()
        expect(self.page.locator("#gmail-secrets")).to_be_hidden()
        expect(self.page.locator("#save-secrets")).to_be_disabled()
        start = len(self.calls)
        self.page.locator('#alerts-step [data-go="5"]').click()
        expect(self.page.locator('#setup-stepper [data-step="5"]')).to_have_attribute("aria-current", "step")
        run = self.page.locator("#run-first-scan")
        expect(run).to_be_enabled()
        expect(self.page.locator("#open-actions")).to_be_hidden()
        self.assertEqual(self.calls[start:], [])
        run.click()
        if not tracked:
            expect(self.page.locator("#publication-status")).to_contain_text("GitHub accepted the first scan request.")
        expect(self.page.locator("#scan-progress")).to_have_text(
            "Completed successfully"
            if tracked else "Live status unavailable. Check GitHub Actions before trying again."
        )
        expect(run).to_be_disabled()
        self.assert_cleared("#scan-github-token")
        actions = self.page.locator("#open-actions")
        expect(actions).to_be_visible()
        expect(actions).to_have_attribute("href", f"https://github.com/{REPO}/actions")
        viewer = self.page.get_by_role("link", name="Open Private Job Viewer")
        expect(viewer).to_have_attribute("href", "jobs.html")
        viewer.click()
        expect(self.page).to_have_url(f"{ORIGIN}/jobs.html")
        expect(self.page.locator("#token")).to_have_value(self.credential)
        expect(self.page.locator('#repo')).to_have_value(REPO)
        self.assertIsNone(self.page.evaluate('sessionStorage.getItem("ai_job_radar_handoff")'))
        expected = [
            GitHubCall("GET", "", ""),
            GitHubCall("GET", f"/git/ref/heads/{BRANCH}", ""),
            GitHubCall("POST", DISPATCH, json.dumps({"ref": BRANCH}, separators=(",", ":"))),
        ]
        if tracked:
            expected.append(GitHubCall("GET", RUN_PATH, ""))
        self.assertEqual(self.calls[start:], expected)
        self.assertFalse(any(call.path.startswith(ACTIONS_PREFIX) for call in self.calls))

    def test_viewer_only_scan_with_204_uses_actions_fallback(self) -> None:
        self.assert_viewer_only_scan(tracked=False)

    def test_viewer_only_scan_with_200_tracks_exact_run(self) -> None:
        self.assert_viewer_only_scan(tracked=True)

    def test_viewer_only_can_save_just_the_optional_gemini_key(self) -> None:
        from playwright.sync_api import expect

        self.publish_profile("none")
        start = len(self.calls)
        self.page.locator("#save-gemini-key").check()
        self.page.locator("#setup-gemini-key").fill("synthetic-viewer-gemini-key")
        self.page.locator("#secrets-consent").check()
        self.page.locator("#save-secrets").click()
        expect(self.page.locator("#publication-status")).to_contain_text("No scan has been started.")
        self.assert_cleared("#setup-gemini-key")
        self.assert_encrypted(self.calls[start:], {"GEMINI_API_KEY": "synthetic-viewer-gemini-key"})
        self.go_to_step(5)
        expect(self.page.locator("#run-first-scan")).to_be_enabled()
