import socket
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import config as cfg
import job_monitor as jm


class SalaryPreferenceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(socket.socket, "connect", side_effect=AssertionError("offline test")))
        self.enterContext(patch.multiple(
            cfg, MIN_SALARY_USD=4000, MIN_SALARY_BRL=12000, TITLE_KEYWORDS=["support engineer"],
            TECH_ANCHORS=["linux"], ALLOWED_REMOTE_LOCATIONS=["worldwide"],
            MAX_JOB_AGE_DAYS=14, LOCAL_UTC_OFFSET=0, ALLOWED_START_HOUR=9, ALLOWED_END_HOUR=18,
        ))
        self.now = datetime(2026, 12, 9, tzinfo=UTC)
        self.job = {
            "source": "Test", "company": "Example", "title": "Support Engineer",
            "location": "Remote - Worldwide", "url": "https://example.test/jobs/123",
            "description": "Linux troubleshooting. Salary: USD 2,000/month.",
        }

    def test_tri_state_and_legacy_parser_contract(self):
        for text, expected, amount in (
            ("USD 2,000/month", False, "US$ 2,000/mo"),
            ("USD 36k-48k/year", True, "US$ 4,000/mo"),
            ("R$ 12.000,00/mês", True, "R$ 12,000/mo"),
            (None, None, "Not disclosed"),
            ("Competitive pay", None, "Not disclosed"),
            ("EUR 8,000/month", None, "Not disclosed"),
            ("USD 8,00,000/month", None, "Not disclosed"),
            ("USD 8,,000/month", None, "Not disclosed"),
            ("USD 8 000/month", None, "Not disclosed"),
            ("USD 8,000/week", None, "Not disclosed"),
        ):
            with self.subTest(text=text):
                self.assertEqual(jm.assess_salary(text), (expected, amount))
                self.assertEqual(jm.parse_salary_and_validate(text), (expected is not False, amount))

    def test_salary_does_not_change_eligibility_or_fit(self):
        for salary in ("USD 2,000/month", "USD 6,000/month", "Competitive pay", "USD 8,,000/month"):
            with self.subTest(salary=salary):
                job = dict(self.job, description=f"Linux troubleshooting. Salary: {salary}.")
                resume = "Linux troubleshooting"
                postings, _, _ = jm.assess_unique_postings([job], resume_text=resume, target_region=None, now=self.now)
                posting = next(iter(postings.values()))
                self.assertTrue(posting.mandatory)
                self.assertEqual(posting.fit, jm.evaluate_job_fit(job["title"], job["description"], resume_text=resume))

    def test_low_salary_does_not_mask_other_gates(self):
        for fields, reason in (
            ({"location": "Remote - US only"}, "Blocked location"),
            ({"description": self.job["description"] + " Shift: 22:00-03:00 UTC"}, "Outside availability window"),
            ({"published_dt": self.now - timedelta(days=30)}, ""),
        ):
            with self.subTest(fields=fields):
                postings, _, _ = jm.assess_unique_postings(
                    [dict(self.job, **fields)], resume_text="Linux", target_region="Worldwide", now=self.now,
                )
                posting = next(iter(postings.values()))
                self.assertFalse(posting.mandatory)
                self.assertIsNone(posting.fit)
                self.assertEqual(posting.info.partition(":")[0], reason)

    def test_monitor_email_surfaces_localized_status_but_respects_fit_floor(self):
        jobs = [
            self.job,
            dict(self.job, url="https://example.test/jobs/456", description="Linux. Competitive pay."),
            dict(self.job, url="https://example.test/jobs/789", description="Linux. USD 6,000/month."),
            dict(self.job, url="https://example.test/jobs/999"),
        ]
        scores: list[dict[str, int | list[str]]] = [
            {"fit_percent": score, "missing": []} for score in (75, 70, 65, 39)
        ]
        with (
            patch.object(cfg, "MIN_FIT_PERCENT", 40),
            patch.object(cfg, "load_runtime_profile",
                         return_value={"language": "pt-BR", "notification_channel": "email"}),
            patch.object(jm, "enforce_private_actions_guard"),
            patch.object(jm, "load_seen_jobs", return_value={}),
            patch.object(jm, "save_seen_jobs"),
            patch.object(jm, "collect_sources", return_value=(jobs, {})),
            patch.object(jm, "_write_health_summary"),
            patch.object(jm, "evaluate_job_fit", side_effect=scores),
            patch.object(jm, "send_email_digest", return_value=True) as deliver,
        ):
            jm.run_monitor()
        subject, body = deliver.call_args.args
        self.assertIn("3 new job matches", subject)
        self.assertIn("US$ 2,000/mo (estimativa abaixo do seu mínimo)", body)
        self.assertIn("Desconhecido (não informado ou não comparável)", body)
        self.assertIn("US$ 6,000/mo (estimativa atende ao seu mínimo)", body)
        self.assertNotIn("/jobs/999", body)
