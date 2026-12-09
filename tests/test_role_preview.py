import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import config as cfg
import job_monitor as monitor
import role_preview as preview
import weekly_audit as audit

NOW = datetime(2026, 12, 9, tzinfo=UTC)
PROFILE = {
    "experience_years": {"jira": 3, "k8s": 2, "terraform": 1},
    "target_titles": ["Technical   Support Engineer"],
    "target_region": "India",
    "career_preset": "support_sre",
    "senior_only": True,
    "max_job_age_days": 5,
    "utc_offset": "+05:30",
    "start_hour": 8,
    "end_hour": 20,
    "min_salary_brl": 5000,
    "min_salary_usd": 3000,
}
EVIDENCE = "<h2>Requirements</h2><p>Jira. 5+ years of Terraform.</p><h2>Responsibilities</h2><p>Use k8s.</p>"


def job(title: str, **fields: object) -> dict:
    return {
        "title": title, "company": "Example", "url": "https://example.test/jobs/fixture",
        "location": "Remote - India only", "description": EVIDENCE, "published_dt": NOW,
        **fields,
    }


class RolePreviewTests(unittest.TestCase):
    def setUp(self):
        # Fail even if the implementation accidentally uses a real connector.
        self.get = self.enterContext(patch.object(monitor, "safe_get", side_effect=AssertionError("offline only")))
        self.collect = self.enterContext(patch.object(preview, "collect_public_jobs", return_value=([], [])))
        self.load = self.enterContext(patch.object(cfg, "load_runtime_profile"))
        self.fit = self.enterContext(patch.object(monitor, "evaluate_job_fit"))
        self.analyst = self.enterContext(patch.object(audit, "analyze_with_gemini"))
        self.alert = self.enterContext(patch.object(monitor, "send_telegram"))
        self.addCleanup(self.get.assert_not_called)
        self.addCleanup(self.load.assert_not_called)
        self.addCleanup(self.fit.assert_not_called)
        self.addCleanup(self.analyst.assert_not_called)
        self.addCleanup(self.alert.assert_not_called)

    def run_preview(self, rows, **profile):
        source = {"name": "fixture", "jobs": len(rows), "status": "complete"}
        self.collect.return_value = (rows, [source])
        result = preview.preview_roles({**PROFILE, **profile}, now=NOW)
        self.assertEqual(result["sources"], [source])
        return result["suggestions"]

    def test_candidate_requires_two_distinct_matches_in_requirements_or_duties(self):
        rows = [
            job("Client Solutions Specialist"),
            job("Only One Alias", description="Requirements: Kubernetes and k8s."),
            job("Preferred Skills", description="Requirements: Jira.\nNice to have: Kubernetes."),
            job("Company Background", description="About Us: Jira and Kubernetes.\nRequirements: Payroll."),
            job("Insufficient Experience", description="Requirements: Jira.\nResponsibilities: 5+ years of k8s."),
        ]
        self.assertEqual(self.run_preview(rows), [{
            "title": "Client Solutions Specialist", "company": "Example", "location": "Remote - India only",
            "skills": ["jira", "kubernetes"], "gaps": ["terraform"],
        }])

    def test_only_title_scope_is_relaxed(self):
        rows = [
            job("Client Solutions Specialist", description=EVIDENCE + "<p>Shift: 03:00-11:00 UTC.</p>"),
            job("Technical Support Engineer II"),
            job("Client Solutions Intern"),
            job("Sales Specialist"),
            job("Hybrid Client Solutions"),
            job("Wrong Geography", location="Remote - US only"),
            job("Hybrid Location", location="Hybrid - India"),
            job("Local Office Position", location="India"),
            job("Ineligible Visa", description=EVIDENCE + "<p>No visa sponsorship.</p>"),
            job("USD Below Floor", description=EVIDENCE + "<p>USD 1,000 per month.</p>"),
            job("BRL Below Floor", description=EVIDENCE + "<p>R$ 4.000 por mês.</p>"),
            job("Shift Conflict", description=EVIDENCE + "<p>Shift: 00:00-03:00 UTC.</p>"),
            job("Too Old", published_dt=NOW - timedelta(days=6)),
            job("Missing Company", company=None),
            job("Missing URL", url=""),
        ]
        self.assertEqual([row["title"] for row in self.run_preview(rows)], [
            "Client Solutions Specialist", "USD Below Floor", "BRL Below Floor",
        ])
        self.assertEqual([row["title"] for row in self.run_preview([rows[2]], senior_only=False)],
                         ["Client Solutions Intern"])
        self.assertEqual(self.run_preview([job("Missing Anchor", description="Requirements: Python and Go.")],
                                          experience_years={"python": 2, "go": 3}), [])

    def test_best_candidate_per_normalized_title_before_top_twenty_cap(self):
        rows = [
            job("Straße   Specialist", company="Weaker"),
            *(job(f"Other Specialist {i}") for i in range(25)),
            job("STRASSE\tSpecialist", company="Stronger", description="Requirements: Jira, k8s, Terraform."),
            job("STRASSE Specialist", company="Tied", description="Requirements: Jira, k8s, Terraform."),
        ]
        suggestions = self.run_preview(rows)
        self.assertEqual(len(suggestions), 20)
        self.assertEqual(suggestions[0]["title"], "STRASSE Specialist")
        self.assertEqual(suggestions[0]["company"], "Stronger")
        self.assertEqual(suggestions[-1]["title"], "Other Specialist 18")
        self.assertEqual(sum("strasse" in row["title"].casefold() for row in suggestions), 1)

    def test_casefolded_target_title_is_not_suggested_again(self):
        self.assertEqual(self.run_preview([job("STRASSE\tSpecialist")], target_titles=[" Straße  Specialist "]), [])

    def test_configuration_restored_on_success_and_error(self):
        with patch.multiple(cfg, TITLE_KEYWORDS=["previous"], MIN_SALARY_USD=123, MAX_JOB_AGE_DAYS=17):
            self.run_preview([job("Client Solutions Specialist")])
            with (
                patch.object(audit, "_skill_evidence", side_effect=RuntimeError("fixture")),
                self.assertRaises(RuntimeError),
            ):
                self.run_preview([job("Client Solutions Specialist")])
            self.assertEqual((cfg.TITLE_KEYWORDS, cfg.MIN_SALARY_USD, cfg.MAX_JOB_AGE_DAYS), (["previous"], 123, 17))

    def test_main_writes_exactly_one_json_result(self):
        self.collect.return_value = ([job("Client Solutions Specialist", published_dt=None)], [])
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("sys.stdin", io.StringIO(json.dumps(PROFILE))), redirect_stdout(stdout), redirect_stderr(stderr):
            self.assertEqual(preview.main(), 0)
        self.assertEqual(set(json.loads(stdout.getvalue())), {"suggestions", "sources"})
        self.assertEqual(len(stdout.getvalue().splitlines()), 1)
        self.assertEqual(stderr.getvalue(), "")

    def test_bad_or_extra_profile_values_do_not_collect_or_echo_input(self):
        for payload in ('{"bad"', '[]', '{"api_key":"DO_NOT_ECHO"}', '{"utc_offset":NaN}',
                        '{"experience_years":{"sql":true}}', '{"start_hour":24}', " " * 65_537):
            with self.subTest(payload=payload[:50]):
                stdout, stderr = io.StringIO(), io.StringIO()
                with patch("sys.stdin", io.StringIO(payload)), redirect_stdout(stdout), redirect_stderr(stderr):
                    self.assertEqual(preview.main(), 2)
                self.assertEqual(stdout.getvalue(), "")
                self.assertTrue(stderr.getvalue())
                self.assertNotIn("DO_NOT_ECHO", stderr.getvalue())
        self.collect.assert_not_called()


class RegionEligibilityParityTests(unittest.TestCase):
    def test_preview_matches_loaded_profile_region_eligibility(self):
        # Canada is neither a default remote location nor in a region alias group.
        profile = {**PROFILE, "target_region": "Canada"}
        rows = [
            job("Canadian Client Specialist", location="Remote - Canada only"),
            job("Global Client Specialist", location="Remote - Worldwide"),
            job("US Client Specialist", location="Remote - Worldwide (US only)"),
        ]
        expected = [rows[0]["title"], rows[1]["title"]]
        with (
            patch.object(preview, "collect_public_jobs", return_value=(rows, [])),
            patch.object(monitor, "safe_get", side_effect=AssertionError("offline only")),
            patch.object(cfg, "load_runtime_profile", side_effect=AssertionError("preview must not load a profile")),
        ):
            suggestions = preview.preview_roles(profile, now=NOW)["suggestions"]
        preview_titles = [row["title"] for row in suggestions]

        with (
            TemporaryDirectory(prefix="tmp_rovodev_profile_", dir=Path(__file__).resolve().parents[1]) as root,
            patch.dict(vars(cfg)),
            patch.object(cfg, "load_registry", return_value={}),
        ):
            profile_path = Path(root) / "user_profile.json"
            profile_path.write_text(json.dumps(profile), encoding="utf-8")
            loaded = cfg.load_runtime_profile(str(profile_path))
            # Keep the postings identical and bypass only target-title scope in the production filter.
            production_titles = [
                row["title"] for row in rows if monitor.passes_mandatory_filters(
                    row["title"], row["location"], row["description"],
                    target_region=loaded.get("target_region"), now=NOW, skip_role_scope=True,
                )[0]
            ]

        self.assertCountEqual(production_titles, expected)
        self.assertCountEqual(preview_titles, production_titles)


class PublicCollectionTests(unittest.TestCase):
    def test_collects_only_allowlisted_connectors_and_reports_failures(self):
        empty = monitor.SourceJobs()
        empty.valid_listings = 1
        failed = monitor.SourceJobs()
        failed.fail("transport")
        capped = monitor.SourceJobs()
        capped.pagination_stop = "page_cap"
        posting = job("Client Solutions Specialist")
        capped.append(posting)
        with (
            patch.object(monitor, "fetch_himalayas", return_value=capped) as himalayas,
            patch.object(monitor, "fetch_jobicy", return_value=failed) as jobicy,
            patch.object(monitor, "fetch_remotive", side_effect=OSError("do not log connector details")) as remotive,
            patch.object(monitor, "fetch_weworkremotely", return_value=empty) as wwr,
            patch.object(monitor, "iter_source_tasks") as all_sources,
            patch.object(monitor, "safe_get") as transport,
            self.assertLogs(preview.logger, "WARNING") as logs,
        ):
            jobs, sources = preview.collect_public_jobs()
        self.assertEqual(jobs, [posting])
        self.assertEqual(sources, [
            {"name": "Himalayas (USD)", "jobs": 1, "status": "partial"},
            {"name": "Jobicy LATAM", "jobs": 0, "status": "unavailable"},
            {"name": "Remotive (USD)", "jobs": 0, "status": "unavailable"},
            {"name": "WeWorkRemotely", "jobs": 0, "status": "complete"},
        ])
        self.assertNotIn("do not log connector details", " ".join(logs.output))
        for fetch in (himalayas, jobicy, remotive, wwr):
            fetch.assert_called_once_with()
        all_sources.assert_not_called()
        transport.assert_not_called()
