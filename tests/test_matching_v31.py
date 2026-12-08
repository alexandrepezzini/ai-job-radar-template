import socket
import unittest
from html import escape
from unittest.mock import Mock, patch

import config as cfg
import job_monitor as jm


TITLE = "Platform Engineer"


class MatchingV31Tests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(socket.socket, "connect", side_effect=AssertionError("offline test")))
        self.enterContext(patch.object(socket, "getaddrinfo", side_effect=AssertionError("offline test")))

    def profile(self, experience, weights):
        return patch.multiple(
            cfg,
            USER_EXPERIENCE_YEARS=experience,
            SKILL_WEIGHTS=weights,
            COMMON_TECH_REQUIREMENTS=list(weights),
        )

    def score(self, description, *, title=TITLE):
        return jm.evaluate_job_fit(title, description, resume_text="")

    def test_true_alias_matches_in_both_directions(self):
        for profile_skill, posting_skill in (("k8s", "Kubernetes"), ("kubernetes", "K8s")):
            with self.subTest(profile_skill=profile_skill), self.profile({profile_skill: 3}, {"kubernetes": 5}):
                fit = self.score(f"Requirements:\n- 3+ years of {posting_skill} experience.")
                self.assertEqual(fit["top_ats"], ["Kubernetes"])
                self.assertEqual(fit["missing"], [])

    def test_alias_years_use_maximum_not_sum_or_last_value(self):
        for experience in (
            {"kubernetes": 4, "k8s": 2},
            {"kubernetes": 2, "k8s": 4},
            {"k8s": 4, "kubernetes": 0},
        ):
            with self.subTest(experience=experience), self.profile(experience, {"kubernetes": 5}):
                self.assertEqual(self.score("Requirements:\n- 4+ years of K8s.")["top_ats"], ["Kubernetes"])
                self.assertEqual(self.score("Requirements:\n- 5+ years of Kubernetes.")["top_ats"], [])

    def test_zero_year_alias_is_known_but_does_not_meet_a_positive_minimum(self):
        with self.profile({"k8s": 0}, {"kubernetes": 5}):
            unspecified = self.score("Requirements:\n- Kubernetes familiarity.")
            minimum = self.score("Requirements:\n- 1+ years of Kubernetes.")
        self.assertEqual(unspecified["top_ats"], ["Kubernetes"])
        self.assertEqual(unspecified["missing"], [])
        self.assertEqual(minimum["top_ats"], [])

    def test_about_and_benefits_do_not_change_plain_text_requirements(self):
        requirements = "Requirements:\n- 2+ years of Python experience."
        description = (
            f"About Us:\nWe build products with Terraform.\n\n{requirements}\n\n"
            "Benefits:\nWe offer 10 years of Python training and a Docker course."
        )
        with self.profile({"python": 2}, {"python": 5, "terraform": 2, "docker": 2}):
            baseline = self.score(requirements)
            actual = self.score(description)
        self.assertEqual(baseline["top_ats"], ["Python"])
        self.assertEqual(actual, baseline)

    def test_greenhouse_html_ingestion_keeps_about_and_benefits_out_of_requirements(self):
        html = """
            <h2>About Us</h2><p>Our product is built with Terraform.</p>
            <h2>Requirements</h2><ul><li>2+ years of Python experience.</li></ul>
            <h2>Benefits</h2><ul><li>10 years of Python training and a Docker course.</li></ul>
        """
        response = Mock(status_code=200)
        response.json.return_value = {"jobs": [{"title": TITLE, "content": escape(html)}]}
        with (
            patch.object(jm, "safe_get", return_value=response) as get,
            self.profile({"python": 2}, {"python": 5, "terraform": 2, "docker": 2}),
        ):
            job, = jm.fetch_greenhouse("example")
            actual = self.score(job["description"], title=job["title"])
            baseline = self.score("Requirements:\n- 2+ years of Python experience.")
        get.assert_called_once()
        self.assertEqual(baseline["top_ats"], ["Python"])
        self.assertEqual(actual, baseline)

    def test_absent_preferred_skill_does_not_reduce_the_score(self):
        requirements = "Requirements:\n- Python experience."
        with self.profile({"python": 2}, {"python": 5, "terraform": 5}):
            baseline = self.score(requirements)
            actual = self.score(f"{requirements}\n\nPreferred Qualifications:\n- Terraform experience.")
        self.assertEqual(actual["top_ats"], ["Python"])
        self.assertEqual(actual["req_percent"], baseline["req_percent"])
        self.assertEqual(actual["fit_percent"], baseline["fit_percent"])

    def test_matching_preferred_only_skill_never_lowers_the_score(self):
        description = "Preferred Qualifications:\n- Terraform experience."
        with self.profile({}, {"terraform": 0.8}):
            baseline = self.score(description)
        with self.profile({"terraform": 2}, {"terraform": 0.8}):
            matched = self.score(description)
        self.assertIn("Terraform", matched["top_ats"])
        self.assertGreater(matched["req_percent"], baseline["req_percent"])

    def test_mandatory_skill_takes_precedence_over_a_preferred_mention(self):
        required = "Requirements:\n- Python experience.\n- 5+ years of Kubernetes experience."
        preferred = "Preferred Qualifications:\n- K8s familiarity."
        with self.profile({"python": 3, "kubernetes": 3}, {"python": 5, "kubernetes": 5}):
            baseline = self.score(required)
            self.assertEqual(baseline["top_ats"], ["Python"])
            self.assertLess(baseline["req_percent"], self.score("Requirements:\n- Python experience.")["req_percent"])
            for description in (f"{required}\n\n{preferred}", f"{preferred}\n\n{required}"):
                with self.subTest(description=description):
                    self.assertEqual(self.score(description), baseline)

    def test_aws_alone_does_not_count_as_cloud(self):
        for experience in ({"aws": 3}, {"aws": 3, "cloud": 3}):
            with self.subTest(experience=experience), self.profile(experience, {"aws": 5, "cloud": 5}):
                fit = self.score("Requirements:\n- Experience with AWS.")
                self.assertEqual(fit["top_ats"], ["AWS"])
                self.assertEqual(fit["missing"], [])

    def test_json_does_not_award_rest_api_credit(self):
        with self.profile({"python": 3, "rest api": 3}, {"python": 5, "rest api": 5}):
            fit = self.score("Requirements:\n- Process JSON with Python.")
        self.assertEqual(fit["top_ats"], ["Python"])

    def test_strict_experience_is_binary(self):
        description = "Requirements:\n- 5+ years of Python experience."
        for years in (0, 4, 5, 6):
            with self.subTest(years=years), self.profile({"python": years}, {"python": 5}):
                fit = self.score(description)
                self.assertEqual(fit["req_percent"], 100.0 if years >= 5 else 0.0)
                self.assertEqual(fit["top_ats"], ["Python"] if years >= 5 else [])

    def test_repeated_known_canonical_and_alias_mentions_count_once(self):
        required = "Requirements:\n- Kubernetes experience.\n- Terraform experience."
        repeated = f"{required}\n- Kubernetes and K8s familiarity.\n- K8s maintenance."
        with self.profile({"kubernetes": 3, "k8s": 3}, {"kubernetes": 5, "terraform": 5}):
            baseline = self.score(required)
            self.assertEqual(baseline["top_ats"], ["Kubernetes"])
            self.assertEqual(baseline["missing"], ["terraform"])
            self.assertEqual(self.score(repeated), baseline)

    def test_lexical_overlap_respects_an_explicit_resume_snapshot(self):
        description = "Requirements:\n- Python automation."
        with (
            self.profile({}, {}),
            patch.object(jm, "get_full_resume_text", side_effect=AssertionError("profile resume read")),
        ):
            matched = jm.evaluate_job_fit(TITLE, description, resume_text="Python automation")
            empty = jm.evaluate_job_fit(TITLE, description, resume_text="")
        self.assertGreater(matched["tfidf_percent"], empty["tfidf_percent"])
        self.assertEqual(empty["tfidf_percent"], 0.0)
        self.assertEqual(
            jm.compute_tfidf_cosine("Python automation", description),
            jm.compute_lexical_overlap("Python automation", description),
        )
