"""Offline Chromium coverage of the five-step profile wizard with synthetic services."""

import json
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from test_browser_notification_setup import (
    ACTIONS_PREFIX,
    BRANCH,
    CREDENTIAL_FIELDS,
    DISPATCH,
    DOCS,
    ORIGIN,
    REPO,
    TELEGRAM_FIXTURE,
    NotificationBrowserFixture,
)

if TYPE_CHECKING:
    from playwright.sync_api import Route

GEMINI_ORIGIN = "https://generativelanguage.googleapis.com"
GEMINI_KEY = "synthetic-gemini-key"
MODEL = "gemini-3-flash-preview"
DRAFT = "Support Engineer\nJira (3 years)"
CSV = (
    b"First Name,Last Name,Email Address,Company,Position\n"
    b"Fixturegiven,Fixturefamily,connection@example.test,Example Labs,Private Position\n"
    b"Another,Contact,,Example Labs,Private Position\n"
)


class WizardEndToEndTests(NotificationBrowserFixture):
    def setUp(self) -> None:
        self.gemini_bodies: list[str] = []
        super().setUp()

    def route(self, route: "Route") -> None:
        request = route.request
        url = urlsplit(request.url)
        if f"{url.scheme}://{url.netloc}" != GEMINI_ORIGIN:
            super().route(route)
            return
        headers = {"access-control-allow-origin": ORIGIN,
                   "access-control-allow-headers": "content-type, x-goog-api-key",
                   "access-control-allow-methods": "GET, POST"}
        if request.method == "OPTIONS":
            route.fulfill(status=204, headers=headers)
            return
        if request.headers.get("x-goog-api-key") == GEMINI_KEY:
            if request.method == "GET" and url.path == "/v1beta/models" and url.query == "pageSize=100":
                route.fulfill(headers=headers, json={
                    "models": [{"name": f"models/{MODEL}", "supportedGenerationMethods": ["generateContent"]}],
                })
                return
            if request.method == "POST" and url.path == f"/v1beta/models/{MODEL}:generateContent" and not url.query:
                self.gemini_bodies.append(request.post_data or "")
                route.fulfill(headers=headers, json={
                    "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": DRAFT}]}}],
                })
                return
        self.unexpected.append((request.method, url.path))
        route.abort()

    def test_connections_adopt_publish_enable_and_run_telegram_scan(self) -> None:
        from playwright.sync_api import expect

        page = self.page
        page.locator("#connections-file").set_input_files({
            "name": "Connections.csv", "mimeType": "text/csv", "buffer": CSV,
        })
        expect(page.locator("#connections-status")).to_contain_text("1 companies added")
        expect(page.locator("#connections-file")).to_have_value("")
        self.extract_resume()
        page.locator("#titles").fill("Support Engineer")
        page.locator("#region").fill("Worldwide")
        expect(page.locator("#skills")).to_have_value("support=0")
        page.locator("#gemini summary").click()
        page.locator("#gemini-key").fill(GEMINI_KEY)
        expect(page.locator("#gemini-generate")).to_be_disabled()
        page.locator("#gemini-consent").check()
        page.locator("#gemini-generate").click()
        expect(page.locator("#gemini-draft")).to_have_value(DRAFT)
        expect(page.locator("#review")).not_to_have_value(DRAFT)
        page.locator("#gemini-adopt").click()
        expect(page.locator("#review")).to_have_value(DRAFT)
        expect(page.locator("#skills")).to_have_value("support=0\njira=3")
        self.assertEqual(len(self.gemini_bodies), 1)
        prompt = json.loads(self.gemini_bodies[0])["contents"][0]["parts"][0]["text"]
        self.assertEqual(prompt, "<untrusted_data>\nSupport Engineer | Updated runbooks.\n</untrusted_data>")
        self.assertEqual(self.calls, [])

        self.open_publication()
        expect(page.locator("#confirmed")).not_to_be_checked()
        page.locator("#confirmed").check()
        self.verify_destination()
        expect(page.locator("#verified-destination")).to_contain_text(f"{REPO} ({BRANCH})")
        expect(page.locator("#publish")).to_be_disabled()
        page.locator("#publish-consent").check()
        page.locator("#publish").click()
        expect(page.locator("#publication-status")).to_contain_text("published in one commit")
        initial = next(json.loads(call.body)["tree"] for call in self.calls if call.path == "/git/trees")
        self.assertEqual([entry["path"] for entry in initial], ["user_profile.json", "sanitized_resume.md"])
        self.assertEqual(initial[1]["content"], DRAFT + "\n")
        profile = json.loads(initial[0]["content"])
        self.assertEqual(profile["notification_channel"], "none")
        self.assertEqual(profile["network_connections"], {"Example Labs": 2})
        self.assertEqual(profile["experience_years"], {"support": 0, "jira": 3})

        self.go_to_step(4)
        start = len(self.calls)
        page.locator("#channel").select_option("telegram")
        expect(page.locator("#confirmed")).to_be_checked()
        expect(page.locator("#telegram-secrets")).to_be_visible()
        expect(page.locator("#gmail-secrets")).to_be_hidden()
        expect(page.locator("#run-first-scan")).to_be_disabled()
        self.assertEqual(self.calls[start:], [])
        self.save_secrets("telegram", TELEGRAM_FIXTURE)
        expect(page.locator("#publication-status")).to_contain_text("Notification settings saved")
        expect(page.locator('#setup-stepper [data-step="4"]')).to_have_attribute("aria-current", "step")
        expect(page.locator("#save-secrets")).to_be_disabled()
        self.assert_cleared(*CREDENTIAL_FIELDS["telegram"], "#github-token", "#gemini-key")
        saves = self.calls[start:]
        self.assert_encrypted(saves, dict(zip(("TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID"), TELEGRAM_FIXTURE, strict=True)))
        expected_writes = [("PUT", ACTIONS_PREFIX + name) for name in ("TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID")]
        expected_writes += [("POST", "/git/trees"), ("POST", "/git/commits"), ("PATCH", f"/git/refs/heads/{BRANCH}")]
        self.assertEqual(self.writes(saves), expected_writes)
        tree = next(json.loads(call.body) for call in saves if call.path == "/git/trees")
        self.assertEqual(tree["base_tree"], self.new_tree)
        self.assertEqual([entry["path"] for entry in tree["tree"]], ["user_profile.json"])
        self.assertEqual(json.loads(tree["tree"][0]["content"]), {**profile, "notification_channel": "telegram"})
        commit = next(json.loads(call.body) for call in saves if call.path == "/git/commits")
        self.assertEqual(commit["parents"], [self.commit])
        self.assertEqual(commit["tree"], self.channel_tree)
        patch = next(json.loads(call.body) for call in saves if call.method == "PATCH")
        self.assertEqual(patch, {"sha": self.channel_commit, "force": False})
        self.assertEqual(self.current, self.channel_commit)
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        page.evaluate((DOCS.parent / "tests/vendor/axe-4.11.1.min.js").read_text(encoding="utf-8"))
        self.assertEqual(page.evaluate("""async () => (await axe.run('#alerts-step', {
          runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']}
        })).violations.map(item => item.id)"""), [])

        self.go_to_step(5)
        self.return_run_details = True
        start = len(self.calls)
        run = page.locator("#run-first-scan")
        expect(run).to_be_enabled()
        run.click()
        expect(page.locator("#scan-progress")).to_have_text("Completed successfully")
        expect(run).to_be_disabled()
        self.assertEqual(self.writes(self.calls[start:]), [("POST", DISPATCH)])
        self.assertEqual(self.current, self.channel_commit)
        request_bodies = " ".join([*(call.body for call in self.calls), *self.gemini_bodies])
        page_state = page.evaluate("JSON.stringify([localStorage, sessionStorage, document.body.innerText])")
        for private in (self.credential, GEMINI_KEY, *TELEGRAM_FIXTURE,
                        "Fixturegiven", "Fixturefamily", "connection@example.test", "Private Position"):
            self.assertNotIn(private, request_bodies)
            self.assertNotIn(private, page_state)

        # The credential field was emptied after Step 3, so opening the viewer
        # uses the active session credential.
        def serve_viewer_asset(route: "Route") -> None:
            route.fulfill(path=DOCS / urlsplit(route.request.url).path.lstrip("/"))

        for asset in ("jobs.html", "jobs-viewer.mjs", "jobs.css", "status-banner.mjs", "status-banner.css"):
            page.route(f"{ORIGIN}/{asset}", serve_viewer_asset)
        page.locator('#open-private-viewer').click()
        expect(page).to_have_url(f'{ORIGIN}/jobs.html')
        expect(page.locator('#repo')).to_have_value(REPO)
        expect(page.locator('#token')).to_have_value(self.credential)
        self.assertIsNone(page.evaluate("sessionStorage.getItem('ai_job_radar_handoff')"))
        self.assertNotIn(self.credential, page.evaluate('JSON.stringify(localStorage)'))
