import socket
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import config as cfg
import job_monitor as jm
from seen_jobs_state import retain_seen_jobs


class MatchingStage5Tests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(socket.socket, "connect", side_effect=AssertionError("offline test")))

    def test_hash_normalizes_without_stripping_words_or_punctuation(self):
        self.assertEqual(jm.compute_job_hash("  MÉSA\tCorp ", " Cloud  Engineer "),
                         jm.compute_job_hash("mesa corp", "cloud engineer"))
        self.assertNotEqual(jm.compute_job_hash("Mesa", "Engineer"), jm.compute_job_hash("Me", "Engineer"))
        self.assertNotEqual(jm.compute_job_hash("Mesa", "C++ Engineer"), jm.compute_job_hash("Mesa", "C Engineer"))

    def test_legacy_hash_suppresses_alert_without_extending_retention(self):
        first_seen = datetime(2026, 1, 1, tzinfo=UTC)
        company, title = "Mesa Corp", "Platform Engineer"
        old = jm.compute_legacy_job_hash(company, title)
        historic = jm.compute_job_hash(company, title)
        new = jm.compute_posting_hash({"company": company, "title": title, "url": "https://example.test/123"})
        self.assertEqual(len({old, historic, new}), 3)
        record = {"company": company, "title": title, "first_seen": first_seen.isoformat()}
        for key in (old, historic):
            with self.subTest(key=key):
                seen = retain_seen_jobs({key: record}, first_seen + timedelta(days=90))
                self.assertTrue(jm.was_job_seen(seen, company, title, job_hash=new))
                self.assertEqual(seen, {key: record})
                expired = retain_seen_jobs(seen, first_seen + timedelta(days=91))
                self.assertFalse(jm.was_job_seen(expired, company, title, job_hash=new))
        self.assertTrue(jm.was_job_seen({new: record}, company, title, job_hash=new))

    def test_skill_token_and_phrase_boundaries(self):
        cases = (
            ("c++", "Requirements: C++, Linux", True), ("c++", "VC++ or C+++", False),
            ("c#", "Experience in C#.", True), ("c#", "C#foo", False),
            (".net", "Build apps in .NET Core", True), (".net", "example.net", False),
            ("r", "Use R programming", True), ("r", "Use r programming", False),
            ("c", "Embedded C experience", True), ("c", "C++ experience", False),
            ("go", "Go language skills", True), ("go", "go home", False),
            ("support", "Technical Support", True), ("support", "support our team", False),
            ("cloud", "cloud infrastructure", True), ("cloud", "cloud of dust", False),
            ("logs", "Application log analysis", True), ("logs", "logs for the fireplace", False),
        )
        for skill, text, expected in cases:
            with self.subTest(skill=skill, text=text):
                self.assertEqual(bool(jm.skill_pattern(skill).search(text)), expected)

    def test_scoring_uses_snapshot_and_symbol_skill_experience(self):
        self.assertIs(jm.compute_tfidf_cosine, jm.compute_lexical_overlap)
        with (
            patch.multiple(cfg, SKILL_WEIGHTS={"c++": 1}, SKILL_SYNONYMS={},
                           COMMON_TECH_REQUIREMENTS=["c++"], USER_EXPERIENCE_YEARS={"c++": 3}),
            patch.object(jm, "get_full_resume_text", side_effect=AssertionError("resume reread")),
        ):
            insufficient = jm.evaluate_job_fit("Developer", "Required: C++: 5+ years", resume_text="")
            sufficient = jm.evaluate_job_fit("Developer", "Required: 3+ years C++.", resume_text="")
        self.assertEqual(insufficient["top_ats"], [])
        self.assertEqual(sufficient["top_ats"], ["C++"])
        self.assertGreater(sufficient["fit_percent"], insufficient["fit_percent"])

    def test_role_search_terms_are_distinct_phrases(self):
        self.assertEqual(jm.workday_search_terms(["  Data Analyst ", "data analyst", "", "Cloud  Architect"]),
                         ("Data Analyst", "Cloud Architect"))
        self.assertEqual(jm.workday_search_terms([]), ())

    def test_referrals_break_only_exact_ties(self):
        with patch.object(cfg, "NETWORK_CONNECTIONS", {"Wise": 3, "MéSA Corp": 1}):
            self.assertEqual(jm.referral_count("Otherwise Inc"), 0)
            self.assertEqual(jm.referral_count("Wise Inc"), 3)
            self.assertEqual(jm.referral_count("Mesa"), 1)
            self.assertGreater(jm.job_rank_key(81, "Otherwise Inc"), jm.job_rank_key(80, "Wise Inc"))
            self.assertGreater(jm.job_rank_key(80, "Wise Inc"), jm.job_rank_key(80, "Otherwise Inc"))

    def test_salary_by_currency_range_and_period(self):
        cases = (
            ("MX$ 1,500", True, "Not disclosed"), ("C$ 1,500", True, "Not disclosed"),
            ("A$ 1,500", True, "Not disclosed"), ("€ 1,500", True, "Not disclosed"),
            ("£ 1,500", True, "Not disclosed"), ("¥ 1,500", True, "Not disclosed"),
            ("$1,500/month cad", True, "Not disclosed"), ("CAD $1,500", True, "Not disclosed"),
            ("R$ 12.000,00", True, "R$ 12,000/mo"), ("USD 12,000.00", True, "US$ 12,000/mo"),
            ("R$ 144.000,00/ano", True, "R$ 12,000/mo"), ("USD 48,000/year", True, "US$ 4,000/mo"),
            ("USD 48,000 per annum", True, "US$ 4,000/mo"), ("R$ 144.000 anual", True, "R$ 12,000/mo"),
            ("USD 25/hour", True, "US$ 4,000/mo"), ("USD 20/hour", False, "US$ 3,200/mo"),
            ("$3,000-$5,000/month", True, "US$ 5,000/mo"), ("USD 36k-60k/year", True, "US$ 5,000/mo"),
            ("up to $4,000", True, "US$ 4,000/mo"), ("$2,000/month", False, "US$ 2,000/mo"),
            ("$500 stipend", True, "Not disclosed"), ("bolsa: R$ 500", True, "Not disclosed"),
            ("bonus: $100", True, "Not disclosed"),
        )
        with patch.multiple(cfg, MIN_SALARY_USD=4000, MIN_SALARY_BRL=12000):
            for text, accepted, label in cases:
                with self.subTest(text=text):
                    self.assertEqual(jm.parse_salary_and_validate(text), (accepted, label))

    def test_location_uses_target_region_and_allows_hybrid_cloud_roles(self):
        with patch.multiple(cfg, TITLE_KEYWORDS=["cloud engineer"], EXCLUDE_TITLE_KEYWORDS=["hybrid"],
                            TECH_ANCHORS=[], ALLOWED_REMOTE_LOCATIONS=["brazil", "worldwide"]):
            for region, location, expected in (
                ("India", "Remote - India only", True), ("US", "Remote - United States only", True),
                ("USA", "Remote - US only", True), ("India", "Remote - US only, Brazil", False),
                ("Brazil", "Remote - United States only, Worldwide", False),
                ("India", "Remote - only open to candidates in India", True),
            ):
                with self.subTest(region=region, location=location):
                    self.assertIs(jm.passes_mandatory_filters("Hybrid Cloud Engineer", location, "",
                                                             target_region=region)[0], expected)
            self.assertEqual(jm.passes_mandatory_filters("Cloud Engineer (Hybrid)", "Remote - Worldwide", ""),
                             (False, "Blocked: hybrid"))

    def test_schedule_detects_nearest_zone_minutes_and_dst(self):
        summer = datetime(2026, 7, 1, tzinfo=UTC)
        winter = datetime(2026, 1, 1, tzinfo=UTC)
        cases = (
            ("Shift: 9:15-17:45 utc+5:30", summer, "03:45-12:15"),
            ("Shift: 9:15-17:45 IST", summer, "03:45-12:15"),
            ("Shift: 9-5 ET", summer, "13:00-21:00"), ("Shift: 9-5 ET", winter, "14:00-22:00"),
            ("Shift: 9-5 EST", summer, "14:00-22:00"), ("Shift: 9-5 EDT", summer, "13:00-21:00"),
            ("Headquarters in JST, hours: 9-5 ET", summer, "13:00-21:00"),
            ("overlap 4h with PST", summer, "Flexible / async timezone"),
            ("overlap 9-11 PST", summer, "Flexible / async timezone"),
        )
        with patch.multiple(cfg, LOCAL_UTC_OFFSET=0.0, ALLOWED_START_HOUR=0, ALLOWED_END_HOUR=24):
            for text, when, hours in cases:
                with self.subTest(text=text, when=when):
                    accepted, label = jm.analyze_and_validate_schedule(text, now=when)
                    self.assertTrue(accepted)
                    self.assertTrue(label.startswith(hours), label)
        with patch.multiple(cfg, LOCAL_UTC_OFFSET=5.5, ALLOWED_START_HOUR=6, ALLOWED_END_HOUR=22):
            self.assertEqual(jm.analyze_and_validate_schedule("Shift: 9-17 UTC", now=summer),
                             (False, "Outside availability window: 14:30-22:30 (UTC+05:30, from UTC)"))
        with patch.multiple(cfg, LOCAL_UTC_OFFSET=0, ALLOWED_START_HOUR=20, ALLOWED_END_HOUR=5):
            self.assertTrue(jm.analyze_and_validate_schedule("Shift: 22:00-03:00 UTC", now=summer)[0])
            self.assertFalse(jm.analyze_and_validate_schedule("Shift: 02:00-23:00 UTC", now=summer)[0])
