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
