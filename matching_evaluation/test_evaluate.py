import csv
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import evaluate

HERE = Path(__file__).resolve().parent
PROFILES = HERE / "profiles.json"
DEMO_JOBS = HERE / "demo_jobs.csv"
DEMO_LABELS = HERE / "demo_labels.csv"


class ScoringTests(unittest.TestCase):
    def setUp(self):
        self.cfg, self.engine, self.baseline, self.variant = evaluate.load_engine()

    def fit(self, title, description, resume=""):
        return self.engine["evaluate_job_fit"](title, description, resume_text=resume)

    def test_corrected_support_example_falls_below_alert_threshold(self):
        title = "Senior Support Engineer"
        description = "Requirements: Strong customer empathy and workflow documentation."
        text = "Senior Support Engineer troubleshooting customer workflows"
        posting = self.engine["lexical_posting_text"](title, description)
        self.assertAlmostEqual(self.baseline(text, posting), 0.5095351481564149)
        self.assertAlmostEqual(self.variant(text, posting), 0.2830750823091194)
        self.assertEqual(self.fit(title, description, text)["fit_percent"], 39.8)
        self.engine["compute_lexical_overlap"] = self.variant
        self.assertEqual(self.fit(title, description, text)["fit_percent"], 33.0)

    def test_lexical_change_keeps_requirements_and_binary_cutoff(self):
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


class DiagnosticsTests(unittest.TestCase):
    def test_hash_and_job_id_order_only_differ_on_exact_ties(self):
        self.assertEqual(evaluate.production_job_hash(" Exámple  Co ", "ENGINEER"),
                         evaluate.production_job_hash("example co", "Engineer"))
        titles = sorted(("Engineer", "Analyst"), key=lambda title: evaluate.production_job_hash("Example", title))
        jobs = {job_id: {"company": "Example", "title": title} for job_id, title in zip("ab", titles, strict=True)}
        jobs["c"] = {"company": "Example", "title": "Other"}
        ranking = [("a", 60.0, 0, 0), ("b", 60.0, 2, 0), ("c", 60.0, 1, 1)]
        evaluate.sort_ranking(ranking, jobs, production_order=True)
        self.assertEqual([item[0] for item in ranking], ["c", "b", "a"])
        self.assertIsNone(evaluate.boundary_tie(ranking, 1))
        self.assertEqual(evaluate.boundary_tie(ranking, 2), {
            "cutoff": 2, "score": 60.0, "referrals": 0, "group_size": 2,
            "last_included": "b", "first_excluded": "a",
        })
        self.assertIsNone(evaluate.boundary_tie(ranking, 0))
        self.assertIsNone(evaluate.boundary_tie(ranking, 3))
        evaluate.sort_ranking(ranking, jobs, production_order=False)
        self.assertEqual([item[0] for item in ranking], ["c", "a", "b"])

    def test_company_removal_counts_unique_eligible_postings_and_recomputes_volume(self):
        profiles, jobs, labels = evaluate.inputs(PROFILES, DEMO_JOBS, DEMO_LABELS)
        jobs["D02"]["company_group"] = " Example-A "
        report = evaluate.diagnostics(profiles, jobs, labels, "calibration")
        reduced = {key: value for key, value in jobs.items() if key not in {"D01", "D02"}}
        sensitivity = report["company_sensitivity"]
        self.assertEqual(sensitivity["removed_group"], "example-a")
        self.assertEqual(sensitivity["eligible_postings"], 2)
        self.assertEqual(sensitivity["report"], evaluate.evaluate(
            None, profiles, reduced, labels, "calibration", production_order=True, include_ties=True,
        ))
        self.assertTrue(report["inconclusive"])

    def test_diagnostics_conclusively_agree_when_gates_are_not_met(self):
        profiles_path = Path("profiles.json")
        jobs_path = Path("jobs.csv")
        labels_path = Path("labels.csv")
        job_csv = io.StringIO(newline="")
        label_csv = io.StringIO(newline="")
        job_writer = csv.writer(job_csv)
        label_writer = csv.writer(label_csv)
        job_writer.writerow("job_id split company_group company source language title description".split())
        label_writer.writerow("profile_id job_id eligible relevance reason".split())
        postings = [
            ("Python Data Engineer", "Requirements: Python and SQL. Build reporting pipelines.", 2),
            ("Python Analytics Developer", "Requirements: Python and SQL. Automate inventory forecasts.", 2),
            ("Baker", "Prepare bread, pastries, and cakes.", 0),
            ("Florist", "Arrange seasonal bouquets.", 0),
            ("Librarian", "Catalogue new acquisitions.", 0),
            ("Carpenter", "Construct custom cabinetry.", 0),
            ("Gardener", "Maintain public flowerbeds.", 0),
            ("Tailor", "Alter formal garments.", 0),
            ("Photographer", "Capture portraits at events.", 0),
            ("Pianist", "Perform chamber music.", 0),
            ("Potter", "Glaze handmade bowls.", 0),
            ("Beekeeper", "Inspect hives and harvest honey.", 0),
        ]
        for index, (title, description, relevance) in enumerate(postings):
            job_id = f"J{index:02}"
            # Removing the only two-job group leaves ten eligible jobs and one positive.
            company = "Largest" if index in {0, 2} else f"Company {index}"
            job_writer.writerow((job_id, "holdout", company, company, "fixture", "en", title, description))
            reason = "Matches Python and SQL" if relevance else "Unrelated role"
            label_writer.writerow(("python", job_id, 1, relevance, reason))

        files = {
            profiles_path: json.dumps({
                "python": {"resume_text": "Python and SQL", "experience": {"python": 5, "sql": 5}},
            }),
            jobs_path: job_csv.getvalue(),
            labels_path: label_csv.getvalue(),
        }
        with patch.object(Path, "open", autospec=True, side_effect=lambda path, **_: io.StringIO(files[path])):
            profiles, jobs, labels = evaluate.inputs(profiles_path, jobs_path, labels_path)
        report = evaluate.diagnostics(profiles, jobs, labels, "holdout")

        sensitivity = report["company_sensitivity"]
        self.assertEqual(sensitivity["removed_group"], "largest")
        self.assertEqual(sensitivity["report"]["postings"], 10)
        self.assertEqual(sensitivity["report"]["per_profile"]["python"]["baseline"]["relevant_available"], 1)
        self.assertEqual(report["decisions"], {
            "production_order": "does_not_meet_gates",
            "job_id_order": "does_not_meet_gates",
            "without_largest_company": "does_not_meet_gates",
        })
        self.assertIs(report["inconclusive"], False)


class ProtocolTests(unittest.TestCase):
    def test_csv_rejects_missing_or_extra_fields(self):
        for row in ("one", "one,two,three"):
            with (
                self.subTest(row=row),
                patch.object(Path, "open", return_value=io.StringIO(f"a,b\n{row}\n")),
                self.assertRaisesRegex(ValueError, "Malformed CSV"),
            ):
                evaluate.rows(Path("unused.csv"), "a b")

    def test_empty_alert_rate_and_no_relevance_are_undefined(self):
        result = evaluate.metrics([("test", 10, 0)], threshold=40, baseline_volume=1)
        self.assertIsNone(result["ndcg10"])
        self.assertIsNone(result["threshold"]["irrelevant_rate"])
        self.assertEqual(result["matched_volume"]["irrelevant_rate"], 1.0)

    def test_metric_definitions_and_equal_volume(self):
        result = evaluate.metrics([("j1", 39, 2), ("j2", 30, 1), ("j3", 20, 0)], 40, 2)
        self.assertEqual(result["ndcg10"], 1.0)
        self.assertEqual(result["precision5"], 0.2)
        self.assertEqual(result["threshold"]["volume"], 0)
        self.assertEqual(result["matched_volume"], {"volume": 2, "irrelevant": 0, "relevant": 1, "irrelevant_rate": 0})

    def test_demo_is_deterministic_for_both_splits_and_cannot_pass_decision_gate(self):
        profiles, jobs, labels = evaluate.inputs(PROFILES, DEMO_JOBS, DEMO_LABELS)
        for split in ("calibration", "holdout"):
            with self.subTest(split=split):
                report = evaluate.evaluate(None, profiles, jobs, labels, split)
                self.assertEqual(report, evaluate.evaluate(None, profiles, jobs, labels, split))
                self.assertEqual(report["postings"], 3)
                self.assertIsNone(report["gates"])

    def test_demo_cli_accepts_calibration_and_holdout(self):
        for split in ("calibration", "holdout"):
            args = ["evaluate.py", "--jobs", str(DEMO_JOBS), "--labels", str(DEMO_LABELS), "--split", split]
            output = io.StringIO()
            with self.subTest(split=split), patch("sys.argv", args), redirect_stdout(output):
                evaluate.main()
                report = json.loads(output.getvalue())
                self.assertEqual(report["split"], split)
                self.assertEqual(set(report["per_profile"]), {"support_sre", "backend", "cloud_security"})

    def test_partial_label_sheet_is_rejected(self):
        profiles, jobs, labels = evaluate.inputs(PROFILES, DEMO_JOBS, DEMO_LABELS)
        del labels["backend", "D01"]
        with self.assertRaisesRegex(ValueError, "Missing 1 label"):
            evaluate.evaluate(None, profiles, jobs, labels, "calibration")
