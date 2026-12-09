import csv
import io
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from check_pilot_sheets import COLLECTION_FIELDS, REVIEWER_FIELDS, agreement, preflight
from evaluate import HERE, inputs


class PreflightTests(unittest.TestCase):
    def run_preflight(self, *, change_date=False, omit_review=False):
        profiles_path = HERE / "profiles.json"
        jobs_path = HERE / "demo_jobs.csv"
        labels_path = HERE / "demo_labels.csv"
        _, jobs, labels = inputs(profiles_path, jobs_path, labels_path)
        sheets: dict[Path, str] = {}

        def sheet(filename: str, fields: str, data: list[list[str]]) -> Path:
            path = Path(filename)
            with io.StringIO() as buffer:
                writer = csv.writer(buffer)
                writer.writerow(fields.split())
                writer.writerows(data)
                sheets[path] = buffer.getvalue()
            return path

        collection_rows = []
        for job_id, job in jobs.items():
            published = "2026-01-01" if job["split"] == "calibration" else "2026-01-02"
            collection_rows.append([
                job_id, job["company_group"], "shared" if job_id in {"D01", "D02"} else job_id,
                job["source"], published, "2026-01-03", "published", job["split"], "",
            ])
        if change_date:
            for row in collection_rows:
                if row[7] == "holdout":
                    row[4], row[6] = "", "collected"
                    break
        collection = sheet("collection.csv", COLLECTION_FIELDS, collection_rows)
        reviewers = []
        for reviewer in ("a", "b"):
            reviewer_rows = [[reviewer, profile, job, str(int(grade is not None)),
                              str(grade) if grade is not None else "", "Fictional evidence"]
                             for (profile, job), grade in labels.items()]
            if reviewer == "b" and omit_review:
                reviewer_rows.pop()
            reviewers.append(sheet(f"reviewer_{reviewer}.csv", REVIEWER_FIELDS, reviewer_rows))

        original_open = Path.open

        def open_sheet(path, *args, **kwargs):
            if path in sheets:
                return io.StringIO(sheets[path])
            return original_open(path, *args, **kwargs)

        with patch.object(Path, "open", open_sheet):
            return preflight(profiles_path, jobs_path, labels_path, collection, reviewers, date(2026, 1, 1))

    def test_valid_sheets_report_agreement_and_repost_candidates(self):
        report = self.run_preflight()
        self.assertTrue(report["valid"])
        self.assertEqual(report["possible_reposts"]["repeated_original_ids"], [["D01", "D02"]])
        self.assertEqual(report["reviewer_agreement"][0]["relevance_agreement"], 1.0)

    def test_unverified_holdout_date_and_incomplete_review_are_rejected(self):
        report = self.run_preflight(change_date=True, omit_review=True)
        self.assertFalse(report["valid"])
        self.assertTrue(any("no verified date" in error for error in report["errors"]))
        self.assertTrue(any("missing valid label" in error for error in report["errors"]))
        self.assertEqual(report["reviewer_agreement"], [])

    def test_agreement_compares_relevance_only_when_both_are_eligible(self):
        common, extreme, different = ("p", "A"), ("p", "B"), ("p", "C")
        result = agreement({common: 1, extreme: 2, different: None}, {common: 1, extreme: 0, different: 2})
        self.assertEqual(result["eligibility_disagreements"], 1)
        self.assertEqual(result["jointly_eligible_pairs"], 2)
        self.assertEqual(result["relevance_agreement"], 0.5)
        self.assertEqual(result["extreme_disagreements"], [extreme])
        self.assertIsNone(agreement({different: None}, {different: 2})["relevance_agreement"])
