import json
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import core_setup
import job_monitor as monitor
from matches_export import read_snapshot

FUNNEL = {"fetched": 5, "unique": 4, "passed_age": 3, "passed_mandatory": 2, "met_threshold": 1}
DIAGNOSTICS = {
    "funnel": FUNNEL,
    "top_rejections": [{"label": "blocked_location", "count": 1}],
    "top_demanded_skills": [{"label": "python", "count": 2}, {"label": "sql", "count": 2}],
    "top_skill_gaps": [{"label": "sql", "count": 1}],
}


class ScanDiagnosticsTests(unittest.TestCase):
    def test_sunday_schedule_and_setup_toggle(self) -> None:
        workflow = Path(".github/workflows/weekly_audit.yml")
        original = workflow.read_text()
        self.assertIn("    - cron: '30 11 * * 0'", original)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / workflow
            target.parent.mkdir(parents=True)
            target.write_text(original)
            with patch.object(core_setup.os.path, "exists", return_value=True), patch(
                "core_setup.open", side_effect=lambda path, *args, **kwargs: target.open(*args, **kwargs),
            ):
                core_setup.toggle_audit_schedule(False)
                self.assertIn("  #   - cron: '30 11 * * 0'", target.read_text())
                core_setup.toggle_audit_schedule(True)
                self.assertEqual(target.read_text(), original)

    def test_monitor_exports_full_funnel_and_localized_private_summary(self) -> None:
        def posting(key: str, text: str, location: str = "Remote", age: int = 0) -> dict:
            return {
                "company": "Synthetic", "title": "Engineer", "description": text, "location": location,
                "published_dt": datetime.now(UTC) - timedelta(days=age),
                "url": f"https://jobs.example.invalid/{key}", "source": "test",
            }

        good = posting("good", "Requirements: Python")
        jobs = [good, good.copy(), posting("gap", "Requirements: SQL"),
                posting("blocked", "Requirements: Python SQL", "Private Location"),
                posting("stale", "Requirements: Python", age=365)]
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "matches.json"
            summary = Path(folder) / "summary.md"
            with (
                patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary)}, clear=True),
                patch.object(monitor, "MATCHES_PATH", output),
                patch.object(monitor.cfg, "load_runtime_profile",
                             return_value={"notification_channel": "none", "language": "pt-BR"}),
                patch.object(monitor.cfg, "SKILL_WEIGHTS", {"python": 4.0, "sql": 4.0}),
                patch.object(monitor.cfg, "title_rejection_reason", return_value=None),
                patch.object(monitor, "load_seen_jobs", return_value={}),
                patch.object(monitor, "save_seen_jobs"),
                patch.object(monitor, "get_full_resume_text", return_value="Private Résumé"),
                patch.object(monitor, "collect_sources", return_value=(jobs, {})) as collect,
                patch.object(monitor, "passes_mandatory_filters",
                             side_effect=[(True, ""), (True, ""), (True, ""),
                                          (False, "Blocked location: Private Location")]),
                patch.object(monitor, "evaluate_job_fit",
                             side_effect=[{"fit_percent": 90, "missing": []}, {"fit_percent": 10, "missing": ["sql"]}]),
            ):
                monitor.run_monitor(export_local=True)
            collect.assert_called_once()
            self.assertEqual(read_snapshot(output, "matches")["diagnostics"], DIAGNOSTICS)
            report = summary.read_text()
            self.assertIn("Diagnóstico da busca", report)
            self.assertIn("Localização bloqueada", report)
            for private in ("Private", "jobs.example.invalid", "Requirements"):
                self.assertNotIn(private, report)

    def test_strict_optional_diagnostics(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "matches.json"
            base = {"schema_version": 1, "generated_at": "2026-12-11T00:00:00Z", "matches": []}
            path.write_text(json.dumps(base))
            self.assertNotIn("diagnostics", read_snapshot(path, "matches"))
            path.write_text(json.dumps(dict(base, diagnostics=DIAGNOSTICS)))
            self.assertEqual(read_snapshot(path, "matches")["diagnostics"], DIAGNOSTICS)
            for invalid in (
                None, dict(DIAGNOSTICS, url="https://example.invalid"),
                dict(DIAGNOSTICS, funnel=dict(FUNNEL, fetched=True)),
                dict(DIAGNOSTICS, funnel=dict(FUNNEL, fetched=2**53)),
                dict(DIAGNOSTICS, funnel=dict(FUNNEL, unique=6)),
                dict(DIAGNOSTICS, top_rejections=[{"label": "Blocked location: private", "count": 1}]),
                dict(DIAGNOSTICS, top_skill_gaps=[{"label": "private@example.invalid", "count": 1}]),
            ):
                with self.subTest(invalid=invalid):
                    path.write_text(json.dumps(dict(base, diagnostics=invalid)))
                    with self.assertRaises(ValueError):
                        read_snapshot(path, "matches")
