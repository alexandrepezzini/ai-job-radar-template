import io
import json
import os
import stat
import unittest
from contextlib import ExitStack, redirect_stderr
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import config as cfg
import job_monitor as monitor
import export_title_snapshot as exporter
from replay_titles import read_snapshot


class TitleSnapshotTests(unittest.TestCase):
    def setUp(self) -> None:
        workspace = Path(__file__).resolve().parents[1]
        temp = self.enterContext(TemporaryDirectory(prefix="tmp_rovodev_title_snapshot_", dir=workspace))
        self.profile = Path(temp) / "profile.json"
        self.profile.write_text(json.dumps({
            "target_titles": ["private-title"], "target_region": "private-region",
            "network_connections": {"private-company": 3}, "contact": "private-contact",
        }), encoding="utf-8")
        self.profile.with_name("sanitized_resume.md").write_text("private-resume", encoding="utf-8")
        self.output = Path(temp) / "snapshot.json"
        self.enterContext(patch.object(monitor, "safe_get", side_effect=AssertionError("Unexpected HTTP GET")))
        self.enterContext(patch.object(cfg, "load_runtime_profile", side_effect=AssertionError("Runtime profile read")))

    def test_round_trip_preserves_identity_coverage_and_time_without_profile(self) -> None:
        good = monitor.SourceJobs()
        good.extend([
            {"company": "Example", "title": "Engineer", "location": "Remote", "description": "Résumé skills",
             "source": "Greenhouse", "url": "https://example.test/jobs/123", "posting_board": "test-board",
             "posting_id": 12, "published_dt": datetime(2026, 12, 8, 12, tzinfo=UTC),
             "unexpected": {"contact": "private-payload"}},
            {"company": "Example", "title": "Engineer", "location": "Worldwide",
             "url": "https://example.test/jobs/123", "generic_url": True, "published_dt": None},
            {"company": "Example", "title": "Engineer", "location": "Worldwide",
             "url": "https://example.test/jobs/123"},
        ])
        good.valid_listings = 3
        good.pages = 2
        good.pagination_stop = "page_cap"
        failed = monitor.SourceJobs()
        failed.fail("transport")
        empty = monitor.SourceJobs()
        empty.valid_listings = 1
        tasks = [
            ("Greenhouse", lambda: good, ()), ("Greenhouse", lambda: failed, ()),
            ("WeWorkRemotely", lambda: failed, ()), ("RemoteOK", lambda: empty, ()),
        ]
        before = datetime.now(UTC)
        with (
            patch.object(exporter, "_source_tasks", return_value=tasks),
            patch.object(Path, "read_text", autospec=True, side_effect=Path.read_text) as read,
        ):
            exporter.export_snapshot(self.profile, self.output)
        read.assert_called_once_with(self.profile, encoding="utf-8")
        after = datetime.now(UTC)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.output.stat().st_mode), 0o600)
        raw = self.output.read_text(encoding="utf-8")
        self.assertNotIn("private-", raw)
        document = json.loads(raw)
        captured_at, rows = read_snapshot(self.output)
        self.assertLessEqual(before, captured_at)
        self.assertLessEqual(captured_at, after)
        self.assertEqual(captured_at.utcoffset(), timedelta(0))
        self.assertEqual([monitor.compute_posting_hash(row) for row in rows],
                         [monitor.compute_posting_hash(row) for row in good])
        self.assertEqual(rows[0]["published_dt"], good[0]["published_dt"])
        self.assertIsNone(rows[1]["published_dt"])
        self.assertEqual(rows[0]["description"], "Résumé skills")
        self.assertNotIn("unexpected", rows[0])
        coverage = document["coverage"]
        self.assertEqual(coverage["Greenhouse"], {
            "tasks": 2, "jobs": 3, "errors": 1, "pages": 2, "valid_listings": 3,
            "collection_status": "partial", "failure_counts": {"transport": 1}, "pagination_stops": {"page_cap": 1},
            "description_counts": {"description": 1, "title_location_only": 0, "missing": 2},
        })
        self.assertEqual(coverage["WeWorkRemotely"]["collection_status"], "unavailable")
        self.assertEqual(coverage["RemoteOK"]["collection_status"], "complete")
        exclusions = document["capture_scope"]["excluded_sources"]
        self.assertEqual(set(exclusions), {"LinkedIn", "Gupy", "Workday"})
        self.assertTrue(all(source["status"] == "excluded" for source in exclusions.values()))

    def test_only_allowlisted_collectors_run(self) -> None:
        enabled = (
            "greenhouse", "lever", "ashby", "smartrecruiters", "remoteok",
            "weworkremotely", "jobicy", "remotive", "himalayas",
        )
        with ExitStack() as stack:
            allowed = [stack.enter_context(patch.object(monitor, f"fetch_{name}", return_value=monitor.SourceJobs()))
                       for name in enabled]
            forbidden = [stack.enter_context(patch.object(monitor, name)) for name in (
                "fetch_linkedin", "fetch_gupy", "fetch_workday", "iter_source_tasks", "collect_sources",
                "run_monitor", "send_telegram",
            )]
            exporter.export_snapshot(self.profile, self.output)
        for collector in allowed:
            collector.assert_called()
            self.assertNotIn("private-", str(collector.call_args_list))
        for collector in forbidden:
            collector.assert_not_called()

    def test_opt_in_and_no_overwrite(self) -> None:
        self.output.write_text("existing file", encoding="utf-8")
        args = ["export_title_snapshot", "--profile", str(self.profile), "--output", str(self.output)]
        with patch.object(exporter, "_collect") as collect, redirect_stderr(io.StringIO()):
            with patch("sys.argv", args), self.assertRaises(SystemExit) as missing_opt_in:
                exporter.main()
            self.assertEqual(missing_opt_in.exception.code, 2)
            with patch("sys.argv", [*args, "--capture"]), self.assertRaises(SystemExit) as existing_file:
                exporter.main()
            self.assertEqual(existing_file.exception.code, 2)
        collect.assert_not_called()
        self.assertEqual(self.output.read_text(encoding="utf-8"), "existing file")

    def test_exclusive_create_refuses_output_created_during_capture(self) -> None:
        def collect() -> tuple[list[dict[str, object]], dict[str, exporter.SourceCoverage]]:
            self.output.write_text("created during capture", encoding="utf-8")
            return [], {}

        with patch.object(exporter, "_collect", side_effect=collect), self.assertRaises(FileExistsError):
            exporter.export_snapshot(self.profile, self.output)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "created during capture")

    def test_output_under_repository_state_is_rejected(self) -> None:
        with patch.object(exporter, "_collect") as collect:
            with self.assertRaisesRegex(ValueError, "repository state"):
                exporter.export_snapshot(self.profile, exporter._REPO / "state" / self.output.name)
        collect.assert_not_called()
