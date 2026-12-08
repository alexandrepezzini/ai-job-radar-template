import unittest
import config as cfg
import job_monitor as jm

class TestJobEngineAndFilters(unittest.TestCase):
    def setUp(self):
        cfg.TITLE_KEYWORDS = ["support engineer", "cloud security"]
        cfg.EXCLUDE_TITLE_KEYWORDS = ["junior", "intern", "hybrid", "onsite"]
        cfg.TECH_ANCHORS = ["api", "linux", "aws"]
        cfg.ALLOWED_REMOTE_LOCATIONS = ["brazil", "latam", "latin america", "worldwide"]        
        cfg.MIN_SALARY_USD = 4000
        cfg.MIN_SALARY_BRL = 12000
        cfg.LOCAL_UTC_OFFSET = -3
        cfg.ALLOWED_START_HOUR = 6
        cfg.ALLOWED_END_HOUR = 22
        cfg.RESUME_PROFILE_TEXT = "Senior Support Engineer Linux AWS Kubernetes REST API"
        cfg.USER_EXPERIENCE_YEARS = {"linux": 5, "aws": 4, "kubernetes": 3}

    def test_salary_validation(self):
        ok_high, _ = jm.parse_salary_and_validate("Compensation: $6,000/month USD")
        ok_low, _ = jm.parse_salary_and_validate("Salary: $2,000/month USD")
        self.assertTrue(ok_high)
        self.assertFalse(ok_low)

    def test_schedule_window_conversion(self):
        # 9am-5pm EST (UTC-5) -> 11:00-19:00 BRT (UTC-3) -> inside 06:00-22:00
        ok_est, _ = jm.analyze_and_validate_schedule("Working hours: 9am - 5pm EST")
        self.assertTrue(ok_est)
        # 9am-5pm JST (UTC+9) -> 21:00-05:00 BRT (UTC-3) -> outside 06:00-22:00
        ok_jst, _ = jm.analyze_and_validate_schedule("Shift: 9am - 5pm JST")
        self.assertFalse(ok_jst)

    def test_ats_synonym_expansion_2026(self):
        # Job mentions 'k8s' while resume has 'Kubernetes'
        fit = jm.evaluate_job_fit("Senior Support Engineer", "Required: strong K8s, Linux, and AWS troubleshooting.")
        self.assertIn("Kubernetes", fit["top_ats"])
        self.assertGreaterEqual(fit["fit_percent"], 40.0)

    def test_mandatory_filters_end_to_end(self):
        ok, _ = jm.passes_mandatory_filters(
            "Senior Support Engineer",
            "Remote - Latin America",
            "Fully remote role with AWS, Linux, and REST APIs. $5,500/month. Hours: 10am - 6pm EST.",
        )
        self.assertTrue(ok)

if __name__ == "__main__":
    unittest.main()