import unittest
from unittest.mock import patch

import job_monitor as monitor
from i18n import JOB_ALERT_LABELS


class CompanyContextTests(unittest.TestCase):
    def test_exact_aliases(self) -> None:
        for name in ("Toptal", " Crossover, Inc.", "WWR", "Remotive", "", "Confidential"):
            self.assertEqual(monitor.company_disclosure(name), "undisclosed_staffing")
        self.assertEqual(monitor.company_disclosure("Crossover Analytics"), "disclosed")

    def test_advisory_never_blocks_application(self) -> None:
        job = {"company": "Toptal", "title": "Engineer", "location": "Remote",
               "source": "Fixture", "url": "https://fixture.invalid/job"}
        fit = {"top_ats": [], "missing": [], "fit_percent": 80}
        for locale, labels in JOB_ALERT_LABELS.items():
            with patch.object(monitor, "_telegram_post", return_value=True) as send:
                self.assertTrue(monitor.send_telegram("fixture", "1", job, fit, "", 0, locale=locale))
            digest = monitor._job_digest_line((80, "id", "Toptal", "Engineer", job, fit, "", ""), locale=locale)
            for text in (digest, send.call_args.args[2]):
                self.assertIn(labels["undisclosed_staffing"], text)
                self.assertIn(job["url"], text)
                self.assertNotIn("glassdoor.com", text)
                self.assertNotIn("google.com/search", text)

    def test_company_search_url_sanitizes_and_skips_staffing_or_blank(self) -> None:
        self.assertIsNone(monitor.company_search_url(""))
        self.assertIsNone(monitor.company_search_url("   \n\t "))
        self.assertIsNone(monitor.company_search_url("Toptal"))
        self.assertIsNone(monitor.company_search_url("Crossover, Inc."))
        self.assertIsNone(monitor.company_search_url("Confidential"))

        clean = monitor.company_search_url("Acme Cloud & Data")
        if clean is None:
            self.fail("Expected search URL for disclosed company")
        self.assertTrue(clean.startswith("https://www.google.com/search?q="))
        self.assertIn("Acme+Cloud+%26+Data", clean)

        injected = monitor.company_search_url('Bad" Co\n<script>alert(1)</script>')
        if injected is None:
            self.fail("Expected sanitized search URL")
        self.assertTrue(injected.startswith("https://www.google.com/search?q="))
        self.assertNotIn("<script>", injected)
        self.assertNotIn("\n", injected)
        self.assertNotIn('"', injected)

    def test_disclosed_company_without_verified_glassdoor_gets_search_fallback(self) -> None:
        job = {
            "company": "Acme Cloud",
            "title": "Senior Support Engineer",
            "location": "Remote",
            "source": "Fixture",
            "url": "https://fixture.invalid/job/1",
        }
        fit = {"top_ats": ["SQL"], "missing": [], "fit_percent": 82}
        for locale, labels in JOB_ALERT_LABELS.items():
            with (
                patch.object(monitor, "_telegram_post", return_value=True) as send,
                patch.object(monitor, "resolve_glassdoor_url", return_value=None),
            ):
                self.assertTrue(monitor.send_telegram("fixture", "1", job, fit, "", 0, locale=locale))
                digest = monitor._job_digest_line(
                    (82, "id", "Acme Cloud", "Senior Support Engineer", job, fit, "", ""), locale=locale
                )
            for text in (digest, send.call_args.args[2]):
                self.assertIn(labels["company_search"], text)
                self.assertIn("https://www.google.com/search?q=", text)
                self.assertNotIn("glassdoor.com/Overview", text)

        verified_url = "https://glassdoor.com/Overview/Working-at-Atlassian-EI_IE115699.11,20.htm"
        verified_job = {**job, "company": "Atlassian"}
        with (
            patch.object(monitor, "_telegram_post", return_value=True) as send,
            patch.object(monitor, "resolve_glassdoor_url", return_value=verified_url),
        ):
            self.assertTrue(monitor.send_telegram("fixture", "1", verified_job, fit, "", 0, locale="pt-BR"))
            digest = monitor._job_digest_line(
                (82, "id", "Atlassian", "Senior Support Engineer", verified_job, fit, "", ""), locale="pt-BR"
            )
        for text in (digest, send.call_args.args[2]):
            self.assertIn(verified_url, text)
            self.assertNotIn("google.com/search", text)

