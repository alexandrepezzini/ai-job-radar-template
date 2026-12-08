import unittest
from unittest.mock import DEFAULT, patch

import config as cfg
import job_monitor as jm


class TestJobEngineAndFilters(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch.multiple(
                cfg,
                TITLE_KEYWORDS=["support engineer", "cloud security"],
                EXCLUDE_TITLE_KEYWORDS=["junior", "intern", "hybrid", "onsite"],
                TECH_ANCHORS=["api", "linux", "aws"],
                ALLOWED_REMOTE_LOCATIONS=["brazil", "latam", "latin america", "worldwide"],
                MIN_SALARY_USD=4000,
                MIN_SALARY_BRL=12000,
                LOCAL_UTC_OFFSET=-3,
                ALLOWED_START_HOUR=6,
                ALLOWED_END_HOUR=22,
                USER_EXPERIENCE_YEARS={"linux": 5, "aws": 4, "kubernetes": 3},
            )
        )
        self.resume = self.enterContext(
            patch.object(
                jm, "get_full_resume_text", return_value="Senior Support Engineer Linux AWS Kubernetes REST API"
            )
        )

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

    def test_mandatory_filters_reject_outside_shift(self):
        with patch.multiple(cfg, ALLOWED_START_HOUR=9, ALLOWED_END_HOUR=18):
            ok, reason = jm.passes_mandatory_filters(
                "Senior Support Engineer",
                "Remote - Latin America",
                "Linux and AWS. Shift: 22:00\N{EN DASH}06:00 UTC",
            )
        self.assertFalse(ok)
        self.assertIn("Outside availability window: 19:00-03:00", reason)

    def test_mandatory_filters_accept_inside_shift(self):
        with patch.multiple(cfg, ALLOWED_START_HOUR=9, ALLOWED_END_HOUR=18):
            result = jm.passes_mandatory_filters(
                "Senior Support Engineer",
                "Remote - Latin America",
                "Linux and AWS. Shift: 12:00\N{EN DASH}21:00 UTC",
            )
        self.assertEqual(result, (True, "Not disclosed"))

    def test_fit_does_not_credit_unknown_required_or_preferred_skills(self):
        title = "Platform Engineer"
        description = "Required: Kubernetes and Terraform. Preferred qualifications: Docker."
        self.resume.return_value = "Support analyst with SQL troubleshooting experience"
        with patch.object(cfg, "USER_EXPERIENCE_YEARS", {"support": 5, "sql": 3}):
            no_overlap = jm.evaluate_job_fit(title, description)
        self.assertLess(no_overlap["fit_percent"], 10.0)
        self.assertEqual(no_overlap["req_percent"], 0.0)
        self.assertEqual(no_overlap["top_ats"], [])

    def test_fit_credits_known_required_and_preferred_skills(self):
        title = "Platform Engineer"
        description = "Required: Kubernetes and Terraform. Preferred qualifications: Docker."
        self.resume.return_value = "Support analyst with SQL troubleshooting experience"
        with patch.object(cfg, "USER_EXPERIENCE_YEARS", {"support": 5, "sql": 3}):
            no_overlap = jm.evaluate_job_fit(title, description)
        with patch.object(cfg, "USER_EXPERIENCE_YEARS", {"kubernetes": 3, "docker": 2}):
            partial_overlap = jm.evaluate_job_fit(title, description)
        self.assertGreater(partial_overlap["fit_percent"], no_overlap["fit_percent"])
        self.assertEqual(partial_overlap["top_ats"], ["Kubernetes", "Docker"])

    def test_fit_requires_stated_experience_years(self):
        for wording in ("5+ years Kubernetes", "5+ years K8s", "Kubernetes: 5+ years"):
            with self.subTest(wording=wording):
                for years, expected in ((None, []), (0, []), (2, []), (4, []), (5, ["Kubernetes"])):
                    with self.subTest(years=years):
                        profile = {} if years is None else {"kubernetes": years}
                        with patch.object(cfg, "USER_EXPERIENCE_YEARS", profile):
                            fit = jm.evaluate_job_fit("Platform Engineer", f"Required: {wording}.")
                        self.assertEqual(fit["top_ats"], expected)

    def test_mandatory_filters_use_shared_title_rule(self):
        with patch.object(cfg, "title_rejection_reason", return_value="Blocked: junior") as reject:
            result = jm.passes_mandatory_filters("Junior Support Engineer", "Remote", "Linux")
        self.assertEqual(result, (False, "Blocked: junior"))
        reject.assert_called_once_with("Junior Support Engineer")

    def test_monitor_uses_effective_ats_boards_and_preserves_legacy_state(self):
        sources = {
            "fetch_greenhouse": "greenhouse",
            "fetch_lever": "lever",
            "fetch_ashby": "ashby",
        }
        other_sources = (
            "fetch_smartrecruiters",
            "fetch_workday",
            "fetch_gupy",
            "fetch_linkedin",
            "fetch_remoteok",
            "fetch_weworkremotely",
            "fetch_jobicy",
            "fetch_remotive",
            "fetch_himalayas",
        )
        seen = {"_tg_offset": 42}
        effective_boards = {ats: [f"registry-{ats}"] for ats in sources.values()}

        def load_profile():
            # Effective boards are built as part of loading the profile.
            cfg.ATS_BOARDS = effective_boards
            return {}

        with (
            patch.dict(jm.os.environ, {"TELEGRAM_TOKEN": "", "GMAIL_USER": ""}),
            patch.object(cfg, "ATS_BOARDS", {ats: [] for ats in sources.values()}),
            patch.object(cfg, "load_runtime_profile", side_effect=load_profile),
            patch.object(jm, "enforce_private_actions_guard"),
            patch.object(jm, "load_seen_jobs", return_value=seen),
            patch.object(jm, "save_seen_jobs") as save,
            patch.multiple(jm, **dict.fromkeys((*sources, *other_sources), DEFAULT)) as fetchers,
        ):
            for fetch in fetchers.values():
                fetch.return_value = []
            jm.run_monitor()

        for name, ats in sources.items():
            fetchers[name].assert_called_once_with(*effective_boards[ats])
        save.assert_called_once()
        snapshot = save.call_args.args[0]
        self.assertEqual(snapshot["_tg_offset"], 42)
        self.assertEqual(snapshot["source_health"]["Greenhouse"]["zero_runs"], 1)


if __name__ == "__main__":
    unittest.main()
