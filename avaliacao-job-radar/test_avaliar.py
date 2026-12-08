import io
import unittest
from pathlib import Path
from unittest.mock import patch

import avaliar

HERE = Path(__file__).resolve().parent
REPO = HERE.parent


class ScoringTests(unittest.TestCase):
    def setUp(self):
        self.cfg, self.engine, self.baseline, self.variant = avaliar.load_engine(REPO)
        self.cfg.USER_EXPERIENCE_YEARS = {}

    def fit(self, title, description, resume=""):
        return self.engine["evaluate_job_fit"](title, description, resume_text=resume)

    def test_corrected_support_example_not_alerted(self):
        title = "Senior Support Engineer"
        description = "Requirements: Strong customer empathy and workflow documentation."
        text = "Senior Support Engineer troubleshooting customer workflows"
        posting = self.engine["lexical_posting_text"](title, description)
        self.assertAlmostEqual(self.baseline(text, posting), 0.5095351481564149)
        self.assertAlmostEqual(self.variant(text, posting), 0.2830750823091194)
        self.assertEqual(self.fit(title, description, text)["fit_percent"], 39.8)
        self.engine["compute_lexical_overlap"] = self.variant
        self.assertEqual(self.fit(title, description, text)["fit_percent"], 33.0)

    def test_pure_lexical_change_keeps_requirements_and_binary_cutoff(self):
        cases = [("Requirements: Python and SQL.", {"python": 5, "sql": 5}, 47.5)]
        cases.extend(("Requirements: 5+ years Kubernetes.", exp, 0.0)
                     for exp in ({"kubernetes": 4}, {"kubernetes": 0}, {}))
        for description, experience, expected in cases:
            with self.subTest(experience=experience):
                self.cfg.USER_EXPERIENCE_YEARS = experience
                for lexical in (self.baseline, self.variant):
                    self.engine["compute_lexical_overlap"] = lexical
                    self.assertEqual(self.fit("Engineer", description)["req_percent"], expected)
        self.cfg.USER_EXPERIENCE_YEARS = {"python": 5, "sql": 5}
        self.engine["compute_lexical_overlap"] = lambda *_: 0.40
        self.assertEqual(self.fit("Backend Engineer", "Requirements: Python and SQL.")["fit_percent"], 45.2)


class ProtocolTests(unittest.TestCase):
    def test_csv_rejects_missing_or_extra_fields(self):
        for row in ("one", "one,two,three"):
            with (
                self.subTest(row=row),
                patch.object(Path, "open", return_value=io.StringIO(f"a,b\n{row}\n")),
                self.assertRaisesRegex(ValueError, "CSV malformado"),
            ):
                avaliar.rows(Path("unused.csv"), "a b")

    def test_empty_alert_rate_and_no_relevance_are_undefined(self):
        result = avaliar.metrics([("test", 10, 0)], threshold=40, baseline_volume=1)
        self.assertIsNone(result["ndcg10"])
        self.assertIsNone(result["threshold"]["irrelevant_rate"])
        self.assertEqual(result["matched_volume"]["irrelevant_rate"], 1.0)

    def test_metric_definitions_and_equal_volume(self):
        result = avaliar.metrics([("j1", 39, 2), ("j2", 30, 1), ("j3", 20, 0)], 40, 2)
        self.assertEqual(result["ndcg10"], 1.0)
        self.assertEqual(result["precision5"], 0.2)
        self.assertEqual(result["threshold"]["volume"], 0)
        self.assertEqual(result["matched_volume"], {"volume": 2, "irrelevant": 0, "relevant": 1, "irrelevant_rate": 0})

    def test_demo_is_deterministic_for_both_splits_and_cannot_pass_decision_gate(self):
        profiles, jobs, labels = avaliar.inputs(
            HERE / "perfis.json", HERE / "vagas_demo.csv", HERE / "rotulos_demo.csv",
        )
        for split in ("ajuste", "cego"):
            with self.subTest(split=split):
                report = avaliar.evaluate(REPO, profiles, jobs, labels, split)
                self.assertEqual(report, avaliar.evaluate(REPO, profiles, jobs, labels, split))
                self.assertEqual(report["postings"], 3)
                self.assertIsNone(report["gates"])

    def test_partial_label_sheet_is_rejected(self):
        profiles, jobs, labels = avaliar.inputs(
            HERE / "perfis.json", HERE / "vagas_demo.csv", HERE / "rotulos_demo.csv",
        )
        del labels["backend", "D01"]
        with self.assertRaisesRegex(ValueError, "Faltam 1 rótulos"):
            avaliar.evaluate(REPO, profiles, jobs, labels, "ajuste")
