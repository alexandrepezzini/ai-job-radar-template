import json
import os
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import job_monitor as monitor
import weekly_audit as audit
from matches_export import read_snapshot, safe_posting_url, write_matches

NOW = datetime(2026, 12, 10, 12, tzinfo=UTC)


def posting(n: int, **overrides: object) -> dict[str, object]:
    return {
        "id": f"{n:064x}", "title": f"Support Engineer {n}", "company": "Example",
        "location": "Remote", "source": "RemoteOK", "url": f"https://example.test/jobs/{n}",
        "fit_percent": 85, "salary_info": "Not disclosed", **overrides,
    }


class MatchesExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="tmp_rovodev_", dir=Path.cwd())))
        self.path = self.root / "data/latest_matches.json"

    def test_retains_100_by_first_discovery_not_score_or_reobservation(self) -> None:
        write_matches(self.path, [posting(i) for i in range(100)], now=NOW)
        earlier = read_snapshot(self.path, "matches")
        write_matches(self.path, [posting(10, fit_percent=95), posting(100, fit_percent=1)],
                      now=NOW + timedelta(days=1))
        result = read_snapshot(self.path, "matches")
        self.assertEqual(result["schema_version"], 1)
        self.assertEqual(result["generated_at"], "2026-12-11T12:00:00Z")
        rows = result["matches"]
        self.assertEqual(len(rows), 100)
        self.assertEqual(rows[0]["id"], posting(100)["id"])
        old = next(row for row in rows if row["id"] == posting(10)["id"])
        self.assertEqual(old["fit_percent"], 95)
        self.assertEqual(old["matched_at"], earlier["matches"][10]["matched_at"])

    def test_reviews_are_derived_from_verified_company_not_source_url(self) -> None:
        verified = 'https://glassdoor.com/Overview/Working-at-Atlassian-EI_IE115699.11,20.htm'
        write_matches(self.path, [posting(1, company='Atlassian Inc.', glassdoor_url='javascript:alert(1)'),
                                  posting(2, company='Atlassian Consulting', glassdoor_url=verified)], now=NOW)
        rows = {row['company']: row for row in read_snapshot(self.path, 'matches')['matches']}
        self.assertEqual(rows['Atlassian Inc.']['glassdoor_url'], verified)
        self.assertNotIn('glassdoor_url', rows['Atlassian Consulting'])

    def test_equal_discovery_dates_sort_by_fit_and_missing_salary_is_null(self) -> None:
        write_matches(self.path, [posting(1, fit_percent=60), posting(2, fit_percent=90, salary_info='')], now=NOW)
        rows = read_snapshot(self.path, 'matches')['matches']
        self.assertEqual([row['fit_percent'] for row in rows], [90, 60])
        self.assertIsNone(rows[0]['salary_info'])

    def test_export_is_allowlisted_and_urls_do_not_export_tracking_or_credentials(self) -> None:
        write_matches(self.path, [
            posting(1, description="raw description", resume="private resume", url="https://EXAMPLE.test:443/jobs/1?token=dummy#detail"),
            posting(2, url="https://user:dummy@example.test/jobs/2"),
            posting(3, fit_percent=float("nan")),
        ], now=NOW)
        rows = read_snapshot(self.path, "matches")["matches"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(set(rows[0]), {*posting(1), "matched_at"})
        self.assertEqual(rows[0]["url"], "https://example.test/jobs/1")
        for url in ("http://example.test", "//example.test", "https://127.0.0.1", "https://example.test:444/",
                    "https://example.test/\\evil", "https://example.test//evil", "https://x.local/jobs/1",
                    "https://example.test/%0Ajobs", "https://example.test/%5Cevil"):
            with self.subTest(url=url):
                self.assertIsNone(safe_posting_url(url))

    def test_corrupt_history_and_symlink_are_not_overwritten(self) -> None:
        self.path.parent.mkdir()
        original = '{"schema_version": 1, "schema_version": 1}'
        self.path.write_text(original, encoding="utf-8")
        with self.assertRaises(ValueError):
            write_matches(self.path, [posting(1)], now=NOW)
        self.assertEqual(self.path.read_text(), original)
        self.path.unlink()
        target = self.root / "other.json"
        target.write_text("unchanged", encoding="utf-8")
        self.path.symlink_to(target)
        with self.assertRaises(ValueError):
            write_matches(self.path, [], now=NOW)
        self.assertEqual(target.read_text(), "unchanged")

    def test_monitor_requires_opt_in_locally_and_exports_even_if_notification_does_not_send(self) -> None:
        job = {**posting(1), "description": "private raw posting data"}
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(monitor, "MATCHES_PATH", self.path),
            patch.object(monitor.cfg, "load_runtime_profile", return_value={"notification_channel": "email"}),
            patch.object(monitor, "load_seen_jobs", return_value={}),
            patch.object(monitor, "save_seen_jobs"),
            patch.object(monitor, "get_full_resume_text", return_value="private resume"),
            patch.object(monitor, "collect_sources", return_value=([job], {})),
            patch.object(monitor, "passes_mandatory_filters", return_value=(True, "")),
            patch.object(monitor, "evaluate_job_fit", return_value={"fit_percent": 100, "missing": []}),
            patch.object(monitor, "send_email_digest", return_value=False),
        ):
            monitor.run_monitor()
            self.assertFalse(self.path.exists())
            monitor.run_monitor(export_local=True)
        [entry] = read_snapshot(self.path, "matches")["matches"]
        self.assertEqual(entry["id"], monitor.compute_posting_hash(job))
        self.assertNotIn("private", json.dumps(entry))

    def test_monitor_with_alerts_disabled_does_not_send_using_old_secrets(self) -> None:
        job = {**posting(1), "description": "synthetic posting"}
        with (
            patch.dict(os.environ, {"GMAIL_USER": "fixture@example.test"}, clear=True),
            patch.object(monitor, "MATCHES_PATH", self.path),
            patch.object(monitor.cfg, "load_runtime_profile", return_value={"notification_channel": "none"}),
            patch.object(monitor, "load_seen_jobs", return_value={}),
            patch.object(monitor, "save_seen_jobs"),
            patch.object(monitor, "get_full_resume_text", return_value="synthetic resume"),
            patch.object(monitor, "collect_sources", return_value=([job], {})),
            patch.object(monitor, "passes_mandatory_filters", return_value=(True, "")),
            patch.object(monitor, "evaluate_job_fit", return_value={"fit_percent": 100, "missing": []}),
            patch.object(monitor, "send_email_digest") as deliver,
        ):
            monitor.run_monitor(export_local=True)
        deliver.assert_not_called()
        self.assertEqual(len(read_snapshot(self.path, "matches")["matches"]), 1)

    def test_audit_exports_aggregate_health_and_only_manual_skill_evidence(self) -> None:
        job = {**posting(1), "description": "private unstructured description"}
        eligible_job = {**posting(2), "description": "public description"}
        health = {
            "RemoteOK": {
                "jobs": 2, "errors": 0, "collection_status": "complete", "description_counts": {"description": 2},
            },
            "Workday": {"jobs": 0, "errors": 1, "collection_status": "partial", "description_counts": {}},
            "Lever": {"jobs": 0, "errors": 1, "collection_status": "unavailable", "description_counts": {}},
        }
        path = self.path.with_name("latest_audit.json")
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(audit, "AUDIT_PATH", path),
            patch.object(audit, "Path", return_value=self.root / "report.md"),
            patch.object(audit.cfg, "load_runtime_profile", return_value={}),
            patch.object(audit.cfg, "DIRECT_CAREER_URLS", []),
            patch.object(monitor, "get_full_resume_text", return_value="private resume"),
            patch.object(monitor, "collect_sources", return_value=([job, eligible_job], health)),
            patch.object(monitor, "passes_mandatory_filters", side_effect=[
                (False, "Outside target role scope"), (True, ""), (True, ""),
            ]),
            patch.object(monitor, "evaluate_job_fit", return_value={"fit_percent": 100}),
            patch.object(audit, "_profile_skill_patterns", return_value=[None, None]),
            patch.object(audit, "_skill_evidence", return_value=(("Python", "SQL"), (), 2)),
            patch.object(audit, "discover_new_ats_boards", return_value={}),
            patch.object(audit, "auto_register_verified_boards", return_value=[]),
            patch.object(audit, "analyze_with_gemini", return_value=[]),
        ):
            audit.run_weekly_audit(export_local=True)
        result = read_snapshot(path, "audit")
        rows = {row["source"]: row for row in result["source_health"]}
        self.assertEqual(rows["RemoteOK"], {
            "source": "RemoteOK", "status": "complete", "detail_mode": "description",
            "fetched_count": 2, "matched_count": 1,
        })
        self.assertEqual(rows["Workday"]["detail_mode"], "title_location_only")
        self.assertEqual(rows["Workday"]["status"], "partial")
        self.assertEqual(rows["Lever"]["status"], "unavailable")
        self.assertEqual(result["skill_candidates"], [
            {"skill": skill, "title": job["title"], "company": "Example", "url": job["url"]}
            for skill in ("Python", "SQL")
        ])
        self.assertNotIn("private", json.dumps(result))

    def test_career_page_unavailable_is_not_reported_as_empty_success(self) -> None:
        with (
            patch.object(audit, "_robots_allow_career_page", return_value=True),
            patch.object(monitor, "safe_get", return_value=None),
        ):
            jobs = audit.extract_jsonld_jobs("Example", "https://example.test/jobs")
        self.assertEqual(jobs, [])
        self.assertIsInstance(jobs, monitor.SourceJobs)
        self.assertEqual(jobs.errors, 1)
        self.assertEqual(jobs.valid_listings, 0)

    def test_actions_guard_aborts_before_profile_or_export(self) -> None:
        with (
            patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}, clear=True),
            patch.object(monitor, "MATCHES_PATH", self.path),
            patch.object(audit, "AUDIT_PATH", self.path),
            patch.object(monitor.cfg, "load_runtime_profile") as profile,
        ):
            for run in (monitor.run_monitor, audit.run_weekly_audit):
                with self.assertRaises(SystemExit):
                    run(export_local=True)
            profile.assert_not_called()
            self.assertFalse(self.path.exists())

    def test_exports_sanitized_matched_and_missing_skills(self) -> None:
        now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
        row = {
            "id": "a" * 64,
            "title": "Senior Engineer, Security Engineering",
            "company": "Techunting",
            "location": "Remote - Latin America",
            "source": "LinkedIn",
            "url": "https://jobs.example.invalid/security-engineer",
            "fit_percent": 63.9,
            "salary_info": None,
            "matched_at": now.isoformat(),
            "matched_skills": ["SIEM", "SOC", "Incident Response", "SIEM", "<script>x</script>", ""],
            "missing_skills": ["Terraform", "Kubernetes", "x" * 81, "bad\nline"],
        }
        write_matches(self.path, [row], now=now)
        snapshot = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(snapshot["schema_version"], 1)
        saved = snapshot["matches"][0]
        self.assertEqual(saved.get("matched_skills"), ["SIEM", "SOC", "Incident Response"])
        self.assertEqual(saved.get("missing_skills"), ["Terraform", "Kubernetes"])
        reloaded = read_snapshot(self.path, "matches")
        if reloaded is None:
            self.fail("Expected matches snapshot to reload cleanly")
        self.assertEqual(reloaded["matches"][0].get("matched_skills"), ["SIEM", "SOC", "Incident Response"])
        self.assertEqual(reloaded["matches"][0].get("missing_skills"), ["Terraform", "Kubernetes"])
