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
        "url": "https://example.test/role",
        **fields,
    }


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

    def test_direct_career_failure_warns_and_other_jobs_are_kept(self):
        pages = [{"company": company, "url": "https://example.test"} for company in ("Broken", "Working")]

        def fetch(company, url):
            if company == "Broken":
                raise RuntimeError("never log the exception payload")
            return [job("Support career", source="CareerPage (JSON-LD)")]

        with (
            patch.object(audit.cfg, "DIRECT_CAREER_URLS", pages),
            patch.object(audit, "extract_jsonld_jobs", side_effect=fetch),
            self.assertLogs(audit.logger, level="WARNING") as logs,
        ):
            audit.run_weekly_audit()
        self.assertIn("CareerPage (JSON-LD) failed (RuntimeError)", logs.output[0])
        self.assertNotIn("exception payload", logs.output[0])
        report = REPORT.read_text(encoding="utf-8")
        self.assertIn("Fetched postings: 1", report)
        self.assertIn("| CareerPage (JSON-LD) | 1 | 1 |", report)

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
