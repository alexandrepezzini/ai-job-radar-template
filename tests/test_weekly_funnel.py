import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from requests import ConnectionError

import weekly_audit as audit


REPO = Path(__file__).resolve().parents[1]
REPORT = Path("weekly_audit_report.md")


def job(title, *, location="Remote - India only", **fields):
    return {
        "company": "Example",
        "title": title,
        "description": "SQL troubleshooting",
        "location": location,
        "source": "Remotive (USD)",
        "url": f"https://example.test/jobs/{title.lower().replace(' ', '-')}",
        **fields,
    }


class LinkedInPostLeadTests(unittest.TestCase):
    def test_is_disabled_by_default(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(audit.mv, "safe_get") as fetch:
            self.assertEqual(audit.linkedin_post_leads(), [])
            fetch.assert_not_called()

    def test_returns_only_unique_https_post_links_without_fetching_posts(self):
        urls = (
            "https://linkedin.com/posts/example/?tracking=1",
            "https://www.linkedin.com/posts/example",
            "https://www.linkedin.com/jobs/view/123",
            "https://example.test/posts/example",
        )
        response = Mock(status_code=200, text="".join(f"<link>{url}</link>" for url in urls))
        with (
            patch.dict(os.environ, {"LINKEDIN_POST_LEADS": "1"}, clear=True),
            patch.object(audit.cfg, "TITLE_KEYWORDS", ["platform engineer"]),
            patch.object(audit.mv, "safe_get", return_value=response) as fetch,
        ):
            self.assertEqual(audit.linkedin_post_leads(), ["https://www.linkedin.com/posts/example"])
            fetch.assert_called_once()
            self.assertTrue(fetch.call_args.args[0].startswith("https://www.bing.com/search?"))
            self.assertFalse(fetch.call_args.kwargs["allow_redirects"])


class WeeklyFunnelTests(unittest.TestCase):
    def setUp(self):
        workspace = self.enterContext(tempfile.TemporaryDirectory(prefix="tmp_rovodev_audit_", dir=REPO))
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(workspace)
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.profile = {"target_region": "India", "max_job_age_days": 7, "min_fit_percent": 40}
        self.enterContext(patch.object(audit.cfg, "load_runtime_profile", return_value=self.profile))
        for name, value in {
            "MAX_JOB_AGE_DAYS": 7,
            "MIN_FIT_PERCENT": 40,
            "TITLE_KEYWORDS": ["support"],
            "EXCLUDE_TITLE_KEYWORDS": [],
            "TECH_ANCHORS": [],
            "DIRECT_CAREER_URLS": [],
        }.items():
            self.enterContext(patch.object(audit.cfg, name, value))
        self.collect = self.enterContext(patch.object(audit.mv, "collect_sources", return_value=([], {})))
        self.enterContext(patch.object(audit, "discover_new_ats_boards", return_value={}))
        self.enterContext(patch.object(audit, "auto_register_verified_boards", return_value=[]))
        self.gemini = self.enterContext(patch.object(audit, "analyze_with_gemini", return_value=[]))
        self.post = self.enterContext(patch.object(audit.mv.SESSION, "post"))
        self.job_send = self.enterContext(patch.object(audit.mv, "send_telegram"))

    def tearDown(self):
        self.job_send.assert_not_called()

    def test_age_matching_context_and_separate_rankings_reconcile_funnel(self):
        jobs = [
            job("Support qualifies"), job("Support qualifies"), job("Support malformed", url=""),
            job("Support old", published_dt=datetime.now(UTC) - timedelta(days=9)),
            job("Support geo lower", location="Remote - US only"),
            job("Support geo higher", location="Remote - US only"),
            job("Support near lower"), job("Support near higher"), job("Support low fit"),
        ]
        self.collect.return_value = (jobs, {"Remotive (USD)": {"jobs": 9, "errors": 0}})
        scores = {
            "Support qualifies": (40, 35), "Support near lower": (30, 95),
            "Support near higher": (39, 5), "Support low fit": (10, 4),
        }

        def fit(title, description, *, resume_text):
            self.assertEqual(resume_text, "fixture resume")
            percent, lexical = scores[title]
            return {"fit_percent": percent, "tfidf_percent": lexical}

        with (
            patch.object(audit.mv, "get_full_resume_text", return_value="fixture resume") as resume,
            patch.object(audit.mv, "evaluate_job_fit", side_effect=fit) as fit_mock,
            patch.object(audit.mv, "compute_lexical_overlap", side_effect=[0.25, 0.9]),
        ):
            audit.run_weekly_audit()
        report = REPORT.read_text(encoding="utf-8")
        self.collect.assert_called_once_with(self.profile)
        resume.assert_called_once_with()
        self.assertEqual(fit_mock.call_count, 4)
        for line in (
            "Fetched postings: 9", "Unique complete postings: 7", "Passed age filter (7 days): 6",
            "Passed mandatory filters: 4", "Met fit threshold (40%): 1", "Listing older than 7 days",
            "Fit below 40%:** 3", "Individual job alerts sent by this audit: 0",
            "Audit report Telegram delivery: Not attempted",
        ):
            self.assertIn(line, report)
        self.assertIn("Lexical overlap (BM25-style) | Fit %", report)
        self.assertIn("90.0% | Not scored", report)
        self.assertIn("5.0% | 39.0%", report)
        self.assertLess(report.index("Support geo higher"), report.index("Support geo lower"))
        self.assertLess(report.index("Support near higher"), report.index("Support near lower"))
        self.post.assert_not_called()

    def test_per_source_funnel_preserves_global_deduplication(self):
        jobs = [
            job("Support qualifies"),
            job("Support malformed", url=""),
            job("Support qualifies", source="Greenhouse"),
            job("Support stale", source="Greenhouse", published_dt=datetime.now(UTC) - timedelta(days=9)),
            job("Support low fit", source="Greenhouse"),
            job("Support blocked", source=None, location="Remote - US only"),
        ]
        self.collect.return_value = (jobs, {
            "Remotive (USD)": {"jobs": 2, "errors": 0},
            "Greenhouse": {"jobs": 3, "errors": 0},
            "Lever": {"jobs": 0, "errors": 1},
        })
        with (
            patch.object(audit.mv, "compute_lexical_overlap", return_value=0.0),
            patch.object(audit.mv, "evaluate_job_fit", side_effect=[
                {"fit_percent": 40, "tfidf_percent": 10},
                {"fit_percent": 20, "tfidf_percent": 20},
            ]) as fit,
        ):
            audit.run_weekly_audit()
        report = REPORT.read_text(encoding="utf-8")
        self.assertEqual([call.args[0] for call in fit.call_args_list], ["Support qualifies", "Support low fit"])
        for line in (
            "Unique complete postings: 4 (1 duplicates, 1 incomplete excluded)",
            "Passed age filter (7 days): 3", "Passed mandatory filters: 2", "Met fit threshold (40%): 1",
            "| Remotive (USD) | 2 | 1 | 1 | 1 | 1 |",
            "| Greenhouse | 3 | 2 | 1 | 1 | 0 |",
            "| Lever | 0 | 0 | 0 | 0 | 0 |",
            "| Unknown source | 1 | 1 | 1 | 0 | 0 |",
            "Best fit after mandatory filters: 40.0%",
        ):
            self.assertIn(line, report)

    def test_same_title_requisitions_survive_and_best_copy_counts_in_funnel(self):
        url = "https://example.test/jobs?req=101"
        jobs = [
            job("Support Engineer", url=url, source="Thin", published_dt=datetime.now(UTC) - timedelta(days=9)),
            job("Support Engineer", url=url + "&utm_source=feed", source="Thin", description="Thin"),
            job("Support Engineer", url="https://example.test/jobs?req=102", description="Separate requisition"),
            job("Support Engineer", url=url, description="Detailed SQL support responsibilities"),
        ]
        self.collect.return_value = (jobs, {})
        with (
            patch.object(audit.mv, "get_full_resume_text", return_value="fixture resume"),
            patch.object(audit.mv, "evaluate_job_fit", side_effect=lambda title, description, **kwargs: {
                "fit_percent": 20 if description == "Thin" else 80, "tfidf_percent": 35,
            }),
        ):
            audit.run_weekly_audit()
        report = REPORT.read_text(encoding="utf-8")
        for line in (
            "Unique complete postings: 2 (2 duplicates, 0 incomplete excluded)",
            "Passed age filter (7 days): 2", "Passed mandatory filters: 2", "Met fit threshold (40%): 2",
            "| Thin | 2 | 0 | 0 | 0 | 0 |", "| Remotive (USD) | 2 | 2 | 2 | 2 | 2 |",
        ):
            self.assertIn(line, report)

    def test_title_scope_and_under_28_samples_are_scored_separately_and_stay_local(self):
        jobs = [
            job("Fixture title scope weaker", description="moderate", location="Remote - US only"),
            job("Fixture title scope stronger", description="strong", url="http://example.test/role"),
            job("Fixture title scope below cutoff", description="weak"),
            job("Support notable low fit"),
            job("Support weaker low fit"),
        ]
        self.collect.return_value = (jobs, {})
        self.post.return_value = Mock(status_code=200, **{"json.return_value": {"ok": True}})
        with (
            patch.dict(os.environ, {"TELEGRAM_TOKEN": "fixture", "TELEGRAM_CHAT_ID": "1"}),
            patch.object(audit.mv, "compute_lexical_overlap", side_effect=[0.22, 0.9, 0.21]),
            patch.object(audit.mv, "evaluate_job_fit", side_effect=[
                {"fit_percent": 27.9, "tfidf_percent": 8},
                {"fit_percent": 0, "tfidf_percent": 41},
            ]) as fit,
        ):
            audit.run_weekly_audit()
        report = REPORT.read_text(encoding="utf-8")
        self.assertEqual(
            [call.args[0] for call in fit.call_args_list], ["Support notable low fit", "Support weaker low fit"],
        )
        self.assertIn("Outside target role scope:** 3", report)
        self.assertIn("Best fit after mandatory filters: 27.9%", report)
        title_section, low_fit_section = report.split("### Title-scope near misses")[1].split("### Below fit threshold")
        self.assertLess(
            title_section.index("Fixture title scope stronger"), title_section.index("Fixture title scope weaker"),
        )
        self.assertNotIn("Fixture title scope below cutoff", title_section)
        self.assertIn("90.0% | Not scored | N/A", title_section)
        self.assertIn("22.0% | Not scored", title_section)
        self.assertIn("under 28%", low_fit_section)
        self.assertIn("8.0% | 27.9%", low_fit_section)
        self.assertIn("41.0% | 0.0%", low_fit_section)
        self.assertLess(
            low_fit_section.index("Support notable low fit"), low_fit_section.index("Support weaker low fit"),
        )
        self.post.assert_called_once()
        private_diagnostics = ("Fixture title scope", "Support notable low fit", "Best fit after", "Per-Source Funnel")
        for outbound in (self.gemini.call_args.args[0], self.post.call_args.kwargs["json"]["text"]):
            for private_diagnostic in private_diagnostics:
                self.assertNotIn(private_diagnostic, outbound)

    def test_description_candidates_require_role_evidence_and_pass_every_other_gate(self):
        evidence = "<p>We're hiring a <strong>Technical Support Engineer</strong> to investigate SQL incidents.</p>"
        matching = job("Client Solutions | Specialist", description=evidence)
        failures = [
            job("Generic overlap", description="Support customers, troubleshoot Linux and analyze SQL incident logs."),
            job("Other team mention", description="Work with a Technical Support Engineer on SQL incidents."),
            job("Prior experience", description="Required: two years as a Technical Support Engineer with SQL."),
            job("Experience wording", description="We're looking for Technical Support Engineer experience with SQL."),
            job("Missing anchor", description="Role: Technical Support Engineer"),
            job("Wrong region", location="Remote - US only", description=evidence),
            job("Hybrid opening", location="Hybrid - India", description=evidence),
            job("No work model stated", location="India", description=evidence),
            job("Visa restricted", description=evidence + " No visa sponsorship."),
            job("Salary too low", description=evidence + " USD 1,000 per month."),
            job("Shift conflict", description=evidence + " Shift: 00:00-03:00 UTC."),
            job("Sales opening", description=evidence),
            job("Stale opening", description=evidence, published_dt=datetime.now(UTC) - timedelta(days=9)),
        ]
        self.collect.return_value = ([matching, *failures], {})
        self.post.return_value = Mock(status_code=200, **{"json.return_value": {"ok": True}})
        with (
            patch.dict(os.environ, {"TELEGRAM_TOKEN": "fixture", "TELEGRAM_CHAT_ID": "1"}),
            patch.multiple(
                audit.cfg, TITLE_KEYWORDS=["technical support engineer"], EXCLUDE_TITLE_KEYWORDS=["sales"],
                TECH_ANCHORS=["sql"], MIN_SALARY_USD=3000, LOCAL_UTC_OFFSET=0,
                ALLOWED_START_HOUR=6, ALLOWED_END_HOUR=22,
            ),
            patch.object(
                audit.mv, "compute_lexical_overlap",
                side_effect=lambda _, text: 0.99 if text.startswith("Generic overlap") else 0.0,
            ),
            patch.object(audit.mv, "evaluate_job_fit") as fit,
        ):
            audit.run_weekly_audit()
        fit.assert_not_called()
        self.post.assert_called_once()
        report = REPORT.read_text(encoding="utf-8")
        diagnosis = report.split("### Description-based role candidates", 1)[1].split("## Notification Status", 1)[0]
        self.assertIn("unscored, manual review only", diagnosis)
        self.assertIn("| Client Solutions &#124; Specialist | Remote - India only | Technical Support Engineer |",
                      diagnosis)
        self.assertNotIn("investigate SQL incidents", diagnosis)
        self.assertIn("Passed mandatory filters: 0", report)
        self.assertIn("Met fit threshold (40%): 0", report)
        self.assertIn(f"Outside target role scope:** {len(failures) - 1}", report)
        self.assertIn("| Generic overlap |", report)  # Existing lexical-only diagnostic still behaves as before.
        for rejected in failures:
            if rejected["title"] == "Salary too low":
                self.assertIn(rejected["title"], diagnosis)
            else:
                self.assertNotIn(rejected["title"], diagnosis)
        for outbound in (self.gemini.call_args.args[0], self.post.call_args.kwargs["json"]["text"]):
            for private_text in ("Description-based role candidates", matching["title"], "Technical Support Engineer"):
                self.assertNotIn(private_text, outbound)

    def test_suggests_untracked_title_by_skills_without_relaxing_other_filters(self):
        evidence = "<h2>Requirements</h2><p>Jira. 5+ years of Terraform.</p><h2>Responsibilities</h2><p>Use k8s.</p>"
        matching = job("Client Solutions Specialist", description=evidence)
        failures = [
            job("Company text only", description="About Us: Jira and Kubernetes.\nRequirements: Payroll."),
            job("Preferred only", description="Requirements: Jira.\nNice to have: Kubernetes."),
            job("Repeated alias", description="Requirements: Kubernetes and k8s."),
            job("Wrong geography", description=evidence, location="Remote - US only"),
            job("Blocked intern", description=evidence),
            job("Expired opportunity", description=evidence, published_dt=datetime.now(UTC) - timedelta(days=9)),
        ]
        self.collect.return_value = ([matching, *failures], {})
        with (
            patch.multiple(
                audit.cfg, USER_EXPERIENCE_YEARS={"jira": 3, "k8s": 2, "terraform": 1},
                EXCLUDE_TITLE_KEYWORDS=["intern"],
            ),
            patch.object(audit.mv, "compute_lexical_overlap", return_value=0.0),
            patch.object(audit.mv, "evaluate_job_fit") as fit,
        ):
            audit.run_weekly_audit()
        fit.assert_not_called()
        report = REPORT.read_text(encoding="utf-8")
        section = report.split("### Jobs suggested by matching skills", 1)[1].split("## Notification Status", 1)[0]
        self.assertIn("| Client Solutions Specialist | Remote - India only | jira, kubernetes | terraform |", section)
        self.assertNotIn("| terraform,", section)
        self.assertIn("Passed mandatory filters: 0", report)
        for rejected in failures:
            self.assertNotIn(rejected["title"], section)
        self.assertNotIn(matching["title"], self.gemini.call_args.args[0])

    def test_description_candidates_are_bounded_and_keep_encounter_order(self):
        limit = audit.DESCRIPTION_ROLE_LIMIT
        self.collect.return_value = ([
            job(f"Fixture opening {index:02d}", description="Position: Platform Engineer", url="http://example.test")
            for index in range(limit + 2)
        ], {})
        with (
            patch.object(audit.cfg, "TITLE_KEYWORDS", ["platform engineer"]),
            patch.object(audit.mv, "compute_lexical_overlap", return_value=0.0),
            patch.object(audit.mv, "evaluate_job_fit") as fit,
        ):
            audit.run_weekly_audit()
        fit.assert_not_called()
        diagnosis = REPORT.read_text(encoding="utf-8").split("### Description-based role candidates", 1)[1]
        rows = [line for line in diagnosis.splitlines() if line.startswith("| Example |")]
        self.assertEqual([row.split("|")[2].strip() for row in rows],
                         [f"Fixture opening {index:02d}" for index in range(limit)])
        self.assertTrue(all(row.endswith("| N/A |") for row in rows))

    def test_ranked_samples_keep_at_most_ten_and_preserve_ties(self):
        sample: list[audit.NearMiss] = []
        for index, fit in enumerate([8.0] * 11 + [12.0]):
            audit._keep_best(sample, audit.NearMiss("Example", str(index), "Remote", "fixture", "", 25.0, fit))
        self.assertEqual([item.title for item in sample], ["11", *(str(index) for index in range(9))])

    def test_empty_audit_reports_no_best_fit(self):
        audit.run_weekly_audit()
        report = REPORT.read_text(encoding="utf-8")
        self.assertIn("Best fit after mandatory filters: Not scored (no posting passed mandatory filters)", report)

    def test_source_health_reports_telemetry_and_preserves_legacy_totals(self):
        self.collect.return_value = ([], {
            "Complete": {
                "jobs": 0, "errors": 0, "collection_status": "complete", "description_counts": {},
                "failure_counts": {}, "pagination_stops": {"empty_page": 1},
            },
            "Partial": {
                "jobs": 6, "errors": 3, "collection_status": "partial",
                "description_counts": {"description": 3, "title_location_only": 2, "missing": 1},
                "failure_counts": {"request": 2, "access": 1}, "pagination_stops": {"cap": 2, "empty": 1},
            },
            "Unavailable": {
                "jobs": 0, "errors": 1, "collection_status": "unavailable", "description_counts": {},
                "failure_counts": {"request": 1}, "pagination_stops": {},
            },
            "Legacy": {"jobs": 2, "errors": 0},
        })
        self.post.return_value = Mock(status_code=200, **{"json.return_value": {"ok": True}})
        with patch.dict(os.environ, {"TELEGRAM_TOKEN": "fixture", "TELEGRAM_CHAT_ID": "1"}):
            audit.run_weekly_audit()
        report = REPORT.read_text(encoding="utf-8")
        for row in (
            "| Complete | 0 | 0 | complete | 0 | 0 | 0 | None recorded | empty&#95;page: 1 |",
            "| Partial | 6 | 3 | partial | 3 | 2 | 1 | access: 1, request: 2 | cap: 2, empty: 1 |",
            "| Unavailable | 0 | 1 | unavailable | 0 | 0 | 0 | request: 1 | None recorded |",
            "| Legacy | 2 | 0 | Not reported | Not reported | Not reported | Not reported | "
            "Not reported | Not reported |",
        ):
            self.assertIn(row, report)
        telegram = self.post.call_args.kwargs["json"]["text"]
        self.assertIn("Sources with no postings: Complete, Unavailable", telegram)
        self.assertIn("Recorded source errors: 4", telegram)
        self.assertNotIn("request: 2", telegram)
        gemini = self.gemini.call_args.args[0]
        self.assertIn("| Partial | 6 | 3 |\n", gemini)
        self.assertNotIn("Collection status", gemini)

    def test_direct_career_failure_warns_and_other_jobs_are_kept(self):
        pages = [{"company": company, "url": "https://example.test"} for company in ("Broken", "Working")]

        def fetch(company, url):
            if company == "Broken":
                raise RuntimeError("never log the exception payload")
            return [job("Support career", source="CareerPage (JSON-LD)")]

        with (
            patch.object(audit.cfg, "DIRECT_CAREER_URLS", pages),
            patch.object(audit, "extract_jsonld_jobs", side_effect=fetch),
            patch.object(audit.mv, "evaluate_job_fit", return_value={"fit_percent": 20, "tfidf_percent": 8}),
            self.assertLogs(audit.logger, level="WARNING") as logs,
        ):
            audit.run_weekly_audit()
        self.assertIn("CareerPage (JSON-LD) failed (RuntimeError)", logs.output[0])
        self.assertNotIn("exception payload", logs.output[0])
        report = REPORT.read_text(encoding="utf-8")
        self.assertIn("Fetched postings: 1", report)
        self.assertIn(
            "| CareerPage (JSON-LD) | 1 | 1 | Not reported | Not reported | Not reported | "
            "Not reported | Not reported | Not reported |",
            report,
        )
        self.assertIn("| CareerPage (JSON-LD) | 1 | 1 | 1 | 1 | 0 |", report)

    def test_telegram_acknowledgment_is_separate_from_job_delivery(self):
        self.gemini.return_value = ["platform engineer"]
        with patch.dict(os.environ, {"TELEGRAM_TOKEN": "fixture", "TELEGRAM_CHAT_ID": "1"}):
            for outcome, expected in (
                (Mock(status_code=200, **{"json.return_value": {"ok": True}}), "Accepted by Telegram"),
                (Mock(status_code=429), "Not confirmed"),
                (Mock(status_code=200, **{"json.return_value": {"ok": False}}), "Not confirmed"),
                (Mock(status_code=200, **{"json.side_effect": ValueError("bad JSON")}), "Not confirmed"),
                (ConnectionError("private request details"), "Not confirmed"),
            ):
                with self.subTest(expected=expected, outcome=outcome):
                    self.post.reset_mock()
                    self.post.side_effect = [outcome, Mock(status_code=200, **{"json.return_value": {"ok": True}})]
                    if expected == "Not confirmed":
                        with self.assertLogs(audit.logger, level="WARNING") as logs:
                            audit.run_weekly_audit()
                        self.assertIn("Audit report delivery not confirmed", "\n".join(logs.output))
                        self.assertNotIn("private request details", "\n".join(logs.output))
                    else:
                        audit.run_weekly_audit()
                    report = REPORT.read_text(encoding="utf-8")
                    self.assertIn(f"Audit report Telegram delivery: {expected}", report)
                    self.assertIn("Role proposal Telegram delivery: Accepted by Telegram", report)
                    summary, proposals = [call.kwargs["json"] for call in self.post.call_args_list]
                    self.assertIn("Individual job alerts sent by this audit: 0", summary["text"])
                    self.assertNotIn("Accepted by Telegram", summary["text"])
                    self.assertNotIn("on GitHub", summary["text"])
                    self.assertIn("/accept_roles 1", proposals["text"])
                    self.assertNotIn("parse_mode", proposals)
