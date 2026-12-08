"""Failing-first regressions for ambiguous job section headings."""

import unittest
from unittest.mock import patch

import config as cfg
import job_monitor as jm


class SectionHeadingTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(cfg, "USER_EXPERIENCE_YEARS", {"python": 5, "kubernetes": 3}))

    def score(self, description: str):
        # An empty résumé isolates skill scoring from lexical overlap.
        return jm.evaluate_job_fit("Platform Engineer", description, resume_text="")

    def test_role_summary_is_not_discarded_as_company_copy(self):
        expected = self.score("Requirements:\nStrong Python and Kubernetes experience.")
        result = self.score(
            "About the Role\nStrong Python and Kubernetes experience.\n\n"
            "About the Company\nWe use Terraform and Splunk."
        )
        self.assertIn("Python", result["top_ats"])
        self.assertEqual(result, expected)

    def test_explicit_requirements_take_precedence_over_role_summary(self):
        expected = self.score("Requirements: Python experience.")
        result = self.score(
            "About this Position: Our team automates Terraform.\n"
            "2) **Requirements**: Python experience.\nAbout Us: We use Kubernetes."
        )
        self.assertEqual(result, expected)

    def test_compound_heading_reopens_requirements_after_company_intro(self):
        expected = self.score("Requirements:\nBuild systems using Python and Kubernetes.")
        result = self.score(
            "About Us\nWe use Terraform.\n\nResponsibilities & Qualifications\n"
            "Build systems using Python and Kubernetes.\n\nBenefits\nHealth insurance."
        )
        self.assertIn("Kubernetes", result["top_ats"])
        self.assertEqual(result, expected)

    def test_benefits_followed_by_colon_in_prose_does_not_close_requirements(self):
        expected = self.score("Requirements:\nPython and Kubernetes experience.")
        result = self.score(
            "Requirements\n- Share suggestions about benefits: offer Python training.\n- Kubernetes experience."
        )
        self.assertEqual(result, expected)

    def test_numbered_and_emoji_headings_preserve_required_and_preferred(self):
        expected = self.score("Requisitos\nPython.\nDiferenciais\nKubernetes.")
        self.assertEqual(expected["top_ats"], ["Python", "Kubernetes"])
        for required, preferred in (("1. Requisitos", "Diferenciais"), ("Requisitos", "✨ Diferenciais")):
            with self.subTest(required=required, preferred=preferred):
                result = self.score(f"Sobre nós\nUsamos Terraform.\n{required}\nPython.\n{preferred}\nKubernetes.")
                self.assertEqual(result, expected)

    def test_tech_stack_subheading_inherits_company_context(self):
        expected = self.score("Requirements\nPython experience.")
        result = self.score(
            "About Us\nOur Tech Stack\nTerraform and Splunk.\n\nRequirements\nPython experience."
        )
        self.assertEqual(result, expected)

    def test_plain_benefits_word_inside_requirement_is_not_a_heading(self):
        expected = self.score("Requirements\nPython and Kubernetes.")
        result = self.score(
            "Requirements\nPython.\nBuild systems that deliver customer benefits.\nKubernetes."
        )
        self.assertEqual(result, expected)
