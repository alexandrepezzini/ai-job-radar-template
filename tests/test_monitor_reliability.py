import os
import smtplib
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import job_monitor as jm
from scripts.merge_seen_jobs import merge_files, read_seen


FAKE_CREDENTIAL = "dummy"


def posting(n):
    return {"company": "Example", "title": f"Role {n}", "source": "RemoteOK",
            "location": "Remote", "url": f"https://example.test/{n}"}


class TelegramAlertLabelsTests(unittest.TestCase):
    def test_alert_labels_are_localized_without_exposing_markup(self):
        job = {**posting(1), "company": "Example <Company>"}
        fit = {"fit_percent": 72.5, "top_ats": ["Python"], "missing": []}
        for locale, skills_label in (
            ("en-US", "Top matching skills"),
            ("pt-BR", "Principais competências compatíveis"),
            ("es-MX", "Principales habilidades compatibles"),
            ("unknown", "Top matching skills"),
        ):
            with (
                self.subTest(locale=locale),
                patch.object(jm, "referral_count", return_value=2),
                patch.object(jm, "_telegram_post", return_value=True) as deliver,
            ):
                self.assertTrue(jm.send_telegram(FAKE_CREDENTIAL, "123", job, fit, "USD", None, locale=locale))
                message = deliver.call_args.args[2]
                self.assertIn(f"<b>{skills_label}:</b> Python", message)
                self.assertIn("72.5%", message)
                self.assertIn("Example &lt;Company&gt;", message)
                self.assertNotIn("ATS", message)
                self.assertEqual(deliver.call_args.kwargs["parse_mode"], "HTML")


class MonitorReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory(prefix="tmp_rovodev_", dir=Path.cwd())))
        self.summary = self.tmp / "summary.md"
        self.state = self.tmp / "seen.json"
        self.enterContext(patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(self.summary)}, clear=True))
        self.enterContext(patch.object(jm, "enforce_private_actions_guard"))
        self.profile = self.enterContext(patch.object(jm.cfg, "load_runtime_profile", return_value={}))
        load, save = jm.load_seen_jobs, jm.save_seen_jobs
        self.enterContext(patch.object(jm, "load_seen_jobs", side_effect=lambda: load(self.state)))
        self.enterContext(patch.object(jm, "save_seen_jobs", side_effect=lambda value: save(value, self.state)))
        self.enterContext(patch.object(jm, "passes_mandatory_filters", return_value=(True, "Unknown")))
        self.enterContext(patch.object(jm, "evaluate_job_fit", return_value={"missing": [], "fit_percent": 100}))
        self.enterContext(patch.object(jm.time, "sleep"))

    def test_bad_future_and_html_do_not_block_successful_email_or_health(self):
        self.profile.return_value = {"notification_channel": "email"}
        empty_html = Mock(status_code=200)
        empty_html.json.side_effect = ValueError("untrusted body")
        broken = Mock(side_effect=RuntimeError("private request detail"))
        rates: Counter[str] = Counter()

        def get_html(*args, **kwargs):
            rates["jobicy.com:429"] += 1
            return empty_html

        tasks = [("Broken", broken, ()), ("Jobicy LATAM", jm.fetch_jobicy, ()), ("Good", lambda: [posting(1)], ())]
        with (
            patch.object(jm, "iter_source_tasks", return_value=tasks),
            patch.object(jm, "safe_get", side_effect=get_html),
            patch.object(jm, "RATE_LIMIT_STATS", rates),
            patch.object(jm, "send_email_digest", return_value=True) as deliver,
            self.assertLogs(jm.logger, "WARNING") as logs,
        ):
            jm.run_monitor()
        self.assertNotIn("private request detail", str(logs.output))
        self.assertIn("https://example.test/1", deliver.call_args.args[1])
        snapshot = read_seen(self.state)
        self.assertIn(jm.compute_posting_hash(posting(1)), snapshot)
        self.assertEqual(snapshot["source_health"]["Broken"]["errors"], 1)
        self.assertEqual(snapshot["source_health"]["Jobicy LATAM"]["errors"], 1)
        self.assertIn("jobicy.com:429", self.summary.read_text())

    def test_only_successful_smtp_marks_seen(self):
        self.profile.return_value = {"notification_channel": "email"}
        os.environ.update(GMAIL_USER="test@example.test", GMAIL_APP_PASSWORD=FAKE_CREDENTIAL)
        h = jm.compute_posting_hash(posting(1))
        with (
            patch.object(jm, "collect_sources", return_value=([posting(1)], {})),
            patch.object(smtplib, "SMTP_SSL") as smtp,
        ):
            send = smtp.return_value.__enter__.return_value.send_message
            send.side_effect = OSError
            jm.run_monitor()
            self.assertNotIn(h, read_seen(self.state))

            def accept(_message):
                self.assertNotIn(h, read_seen(self.state))
                return {}

            send.side_effect = accept
            jm.run_monitor()
            self.assertIn(h, read_seen(self.state))

    def test_delivers_distinct_same_title_requisitions_and_best_copy_once(self):
        self.profile.return_value = {"notification_channel": "email"}
        first = {**posting(1), "posting_id": "10", "description": "thin"}
        better = {**first, "url": "https://example.test/detail/10", "description": "better evidence"}
        separate = {**first, "url": "https://example.test/detail/11", "posting_id": "11"}
        with (
            patch.object(jm, "collect_sources", return_value=([first, separate, better], {})),
            patch.object(jm, "evaluate_job_fit", side_effect=lambda title, description, **kwargs: {
                "fit_percent": 99 if description == "better evidence" else 80, "missing": [],
            }),
            patch.object(jm, "send_email_digest", return_value=True) as deliver,
        ):
            jm.run_monitor()
            self.assertIn("2 new job matches", deliver.call_args.args[0])
            body = deliver.call_args.args[1]
            self.assertNotIn(first["url"], body)
            self.assertLess(body.index(better["url"]), body.index(separate["url"]))
            self.assertEqual(set(read_seen(self.state)) - {"source_health"}, {
                jm.compute_posting_hash(better), jm.compute_posting_hash(separate),
            })
            jm.run_monitor()
            self.assertIn("No new matches", deliver.call_args.args[0])

    def test_overflow_without_a_digest_stays_unseen(self):
        self._check_overflow(persist=False, notify=True)

    def test_overflow_with_delivered_digest_is_seen(self):
        self._check_overflow(persist=True, notify=True)

    def test_unannounced_digest_does_not_suppress_future_alerts(self):
        self._check_overflow(persist=True, notify=False)

    def _check_overflow(self, *, persist, notify):
        os.environ.update(TELEGRAM_TOKEN="dummy", TELEGRAM_CHAT_ID="123")  # noqa: S106 (mocked transport)
        if persist:
            os.environ.update(GITHUB_ACTIONS="true", GITHUB_REPOSITORY="owner/private", GITHUB_RUN_ID="456")
        with (
            patch.object(jm, "collect_sources", return_value=([posting(n) for n in range(22)], {})),
            patch.object(jm, "send_telegram", return_value=True) as direct,
            patch.object(jm, "_send_telegram_text", return_value=notify) as notice,
        ):
            jm.run_monitor()
        self.assertEqual(direct.call_count, 20)
        self.assertEqual(notice.call_count, 1)
        self.assertEqual("https://github.com/owner/private/actions/runs/456" in notice.call_args.args[2], persist)
        self.assertEqual(len(read_seen(self.state)) - 1, 22 if persist and notify else 20)
        if persist:
            self.assertIn("Additional job matches", self.summary.read_text())

    def test_zero_run_warning_retries_and_health_merges_without_refresh(self):
        os.environ.update(TELEGRAM_TOKEN="dummy", TELEGRAM_CHAT_ID="123")  # noqa: S106 (mocked transport)
        with (
            patch.object(jm, "collect_sources", return_value=([], {"Empty": {"jobs": 0, "errors": 0}})),
            patch.object(jm, "_send_telegram_text", side_effect=[True, True, False, True, True]) as sms,
        ):
            for _ in range(5):
                jm.run_monitor()
        self.assertEqual(["3 scans" in call.args[2] for call in sms.call_args_list], [False, False, True, True, False])
        remote = self.tmp / "remote.json"
        remote.write_text('{"_tg_offset": 1}')
        merge_files(self.state, remote)
        self.assertEqual(read_seen(remote)["source_health"]["Empty"], {
            "jobs": 0, "errors": 0, "zero_runs": 5, "warned": True,
        })

    def test_unicode_chunks_fit_telegram_limit_and_reconstruct_text(self):
        text = "a" * 4095 + "🙂" * 2049
        parts = list(jm._telegram_chunks(text))
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(part.encode("utf-16-le")) <= 8192 for part in parts))
        self.assertEqual("".join(parts), text)

    def test_registry_uses_live_fetchers_and_profile_region(self):
        with (
            patch.object(jm.cfg, "LINKEDIN_BOOLEAN_QUERIES", ["cloud"]),
            patch.object(jm, "fetch_linkedin") as linkedin,
            patch.object(jm, "fetch_remotive") as remotive,
            patch.object(jm, "fetch_himalayas") as himalayas,
        ):
            sources = {label: (fetch, args) for label, fetch, args in jm.iter_source_tasks({"target_region": "India"})}
        self.assertEqual(sources["LinkedIn"], (linkedin, ("cloud", "India")))
        self.assertEqual(sources["Remotive (USD)"], (remotive, ()))
        self.assertEqual(sources["Himalayas (USD)"], (himalayas, ()))
