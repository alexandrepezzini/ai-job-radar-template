"""Compare browser JSON against the actual offline web setup serializer."""

import json
from pathlib import Path
import shutil
import subprocess  # nosec B404
import unittest
from unittest.mock import Mock, patch

import web_setup

MODULE_URL = (Path(__file__).resolve().parents[1] / "docs" / "profile-data.mjs").as_uri()


class ProfileSchemaParityTests(unittest.TestCase):
    def offline(self, locale: str, fields: dict[str, str], files: web_setup.SetupUploads) -> dict[str, object]:
        handler = Mock(request_locale=locale)
        with (
            patch.object(web_setup, "_read_saved_profile", return_value={}),
            patch.object(web_setup, "_read_profile_uploads", return_value="Jira: 3 years"),
            patch.object(web_setup, "write_resume_text") as write,
            patch.object(web_setup, "update_schedule_cron"),
            patch.object(web_setup, "toggle_audit_schedule"),
            patch.object(web_setup, "test_telegram", return_value=False),
            patch.object(web_setup, "test_email", return_value=False),
        ):
            web_setup.SetupHandler._save(handler, Mock(preview_generation=0), fields.copy(), files)
        handler._json_response.assert_called_once()
        self.assertEqual(handler._json_response.call_args.args[0], 200)
        data: object = json.loads(write.call_args.args[1])
        if not isinstance(data, dict):
            self.fail("Offline setup did not save a JSON object")
        return data

    def browser(self, expression: str) -> dict[str, object]:
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node.js is required for browser profile parity")
            return {}
        # Execute only the Node binary and synthetic expressions defined by this test, without a shell.
        result = subprocess.run(  # noqa: S603 # nosec B603
            [node, "--input-type=module", "-"],
            input=(f'import * as data from "{MODULE_URL}";\nconsole.log(JSON.stringify({expression}));'),
            capture_output=True, text=True, timeout=10, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        output: object = json.loads(result.stdout)
        if not isinstance(output, dict):
            self.fail("Browser did not emit a JSON object")
        return output

    def assert_profile(self, offline: dict[str, object], browser: dict[str, object]) -> None:
        self.assertEqual(offline, browser)
        for key, value in offline.items():
            with self.subTest(field=key):
                # Python emits a float for UTC offsets. JSON/JavaScript has one number type.
                if key == "utc_offset":
                    self.assertIs(type(value), float)
                    self.assertIn(type(browser[key]), (int, float))
                else:
                    self.assertIs(type(value), type(browser[key]))
                    if isinstance(value, dict):
                        other = browser[key]
                        if not isinstance(other, dict):
                            self.fail("Expected a JSON map")
                        self.assertEqual({name: type(item) for name, item in value.items()},
                                         {name: type(item) for name, item in other.items()})

    def test_defaults_match_offline_new_profile_for_all_locales(self) -> None:
        for locale in web_setup.WIZARD_DEFAULT_OFFSETS:
            with self.subTest(locale=locale):
                # Checked by default in the local UI; browsers omit unchecked checkboxes on submit.
                offline = self.offline(locale, {"senior_only": "1"}, {})
                browser = self.browser(f"data.makeProfile({{language: {json.dumps(locale)}, skills: 'jira=3'}})")
                self.assert_profile(offline, browser)

    def test_explicit_filters_and_connections_match_with_documented_consent_difference(self) -> None:
        csv = 'First Name,Last Name,Email Address,Company\r\nSample,Person,user@example.test,"Widgets, Inc."\r\n'
        offline = self.offline("pt-BR", {
            "titles": "Support Engineer, Analyst", "geo": "Brazil", "career_preset": "support_sre", "freq": "4x",
            "min_brl": "2400", "min_usd": "600", "min_fit": "95", "max_age": "1", "start_hour": "22",
            "end_hour": "6", "utc_offset": "5.75", "channel": "email", "gemini_opt_in": "1",
        }, {"connections_file": (csv.encode(), "Connections.csv")})
        browser = self.browser(f'''data.makeProfile({{
            titles: 'Support Engineer, Analyst', region: 'Brazil', language: 'pt-BR', careerPreset: 'support_sre',
            schedule: '4x', minSalaryBrl: 2400, minSalaryUsd: 600, minFitPercent: 95, maxJobAgeDays: 1,
            startHour: 22, endHour: 6, utcOffset: 5.75, channel: 'email', seniorOnly: false, skills: 'jira=3',
            networkConnections: data.parseConnectionsCsv({json.dumps(csv)}), gemini_opt_in: true,
        }})''')
        # Browser drafts/downloads cannot grant scheduled AI consent. That requires separate provisioning.
        self.assertIs(offline["gemini_opt_in"], True)
        self.assertIs(browser["gemini_opt_in"], False)
        self.assert_profile({**offline, "gemini_opt_in": False}, browser)

    def test_browser_only_no_alerts_and_offline_only_weekly_schedule(self) -> None:
        # Browser exposes a no-alerts choice; offline UI offers only Telegram and email.
        self.assertEqual(self.browser("data.makeProfile({channel: 'none'})")["notification_channel"], "none")
        # Offline offers weekly; browser's existing optional GitHub cron sync supports daily cadences only.
        self.assertEqual(self.offline("en-US", {"freq": "weekly"}, {})["schedule"], "weekly")
        self.assertEqual(self.browser('''(() => {
            try { data.makeProfile({schedule: 'weekly'}); }
            catch (error) { return {rejected: error instanceof RangeError}; }
            return {rejected: false};
        })()'''), {"rejected": True})
