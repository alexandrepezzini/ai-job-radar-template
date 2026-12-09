import json
import os
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import DEFAULT, patch

import config as cfg
import job_monitor as jm


NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)


class SeenJobsRetentionTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="tmp_rovodev_", dir=Path.cwd())
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "seen_jobs.json"
        self.clock = self.enterContext(patch.object(jm, "datetime", wraps=datetime))
        self.clock.now.return_value = NOW

    def test_load_migrates_legacy_and_compares_aware_timestamps_at_exact_boundary(self):
        expired, boundary, legacy = (char * 64 for char in "abc")
        record = {"company": "Example", "title": "Engineer", "ts": "2026-01-01T12:00:00Z"}
        self.path.write_text(json.dumps({
            expired: {**record, "first_seen": "2026-09-09T08:59:59.999999-03:00"},
            boundary: {**record, "first_seen": "2026-09-09T09:00:00-03:00"},
            legacy: record,
            "_tg_offset": 42,
        }))

        seen = jm.load_seen_jobs(self.path)

        self.assertNotIn(expired, seen)
        self.assertEqual(seen[boundary]["first_seen"], "2026-09-09T09:00:00-03:00")
        self.assertEqual(seen[legacy], {**record, "first_seen": NOW.isoformat()})
        self.assertEqual(seen["_tg_offset"], 42)
        jm.save_seen_jobs(seen, self.path)
        self.clock.now.return_value = NOW + timedelta(days=1)
        reloaded = jm.load_seen_jobs(self.path)
        self.assertNotIn(boundary, reloaded)
        self.assertEqual(reloaded[legacy], seen[legacy])

    def test_monitor_does_not_refresh_or_notify_for_repeat_job(self):
        posting = {"company": "Example", "title": "Engineer", "location": "Remote", "url": "https://example.test/1"}
        h = jm.compute_job_hash(posting["company"], posting["title"])
        first_seen = (NOW - timedelta(days=10)).isoformat()
        original = {"company": "Example", "title": "Engineer", "ts": first_seen, "first_seen": first_seen}
        expired = {**original, "first_seen": (NOW - timedelta(days=91)).isoformat()}
        self.path.write_text(json.dumps({h: original, "f" * 64: expired}))
        load, save = jm.load_seen_jobs, jm.save_seen_jobs
        fetchers = (
            "fetch_greenhouse", "fetch_lever", "fetch_ashby", "fetch_smartrecruiters", "fetch_workday", "fetch_gupy",
            "fetch_linkedin", "fetch_remoteok", "fetch_weworkremotely", "fetch_jobicy", "fetch_remotive",
            "fetch_himalayas",
        )
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(cfg, "load_runtime_profile", return_value={"notification_channel": "email"}),
            patch.object(jm, "enforce_private_actions_guard"),
            patch.object(jm, "load_seen_jobs", side_effect=lambda: load(self.path)),
            patch.object(jm, "save_seen_jobs", side_effect=lambda seen: save(seen, self.path)),
            patch.object(jm, "send_email_digest", return_value=True) as deliver,
            patch.object(jm, "evaluate_job_fit", return_value={"fit_percent": 100, "missing": []}),
            patch.object(jm, "passes_mandatory_filters", return_value=(True, "Not disclosed")),
            patch.multiple(jm, **dict.fromkeys(fetchers, DEFAULT)) as sources,
        ):
            for source in sources.values():
                source.return_value = []
            sources["fetch_remoteok"].return_value = [posting]

            jm.run_monitor()
            snapshot = json.loads(self.path.read_text())
            self.assertIn("source_health", snapshot)
            self.assertEqual({key: value for key, value in snapshot.items() if key != "source_health"}, {h: original})
            self.assertIn("No new matches", deliver.call_args.args[0])

            self.clock.now.return_value = NOW + timedelta(days=81)
            jm.run_monitor()
            observed = self.clock.now.return_value.isoformat()
            self.assertEqual(
                json.loads(self.path.read_text())[jm.compute_posting_hash(posting)],
                {**original, "ts": observed, "first_seen": observed},
            )
            self.assertIn("1 new job matches", deliver.call_args.args[0])
