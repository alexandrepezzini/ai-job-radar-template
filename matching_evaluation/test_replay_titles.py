import csv
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import replay_titles as replay


def posting(number: int, title: str, location: str = "Remote - Brazil") -> dict:
    return {
        "company": "Example Co", "title": title, "location": location,
        "url": f"https://example.test/jobs/{number}", "description": "Remote. Requirements: Jira and Linux.",
    }


class TitleReplayTests(unittest.TestCase):
    def test_only_title_scope_changes_on_the_same_snapshot(self):
        jobs = [
            posting(1, "Financial Analyst"), posting(2, "Solutions Support Engineer"),
            posting(3, "Solutions Support Engineer", "Remote - US only"),
            posting(4, "Junior Solutions Support Engineer"),
        ]
        with (
            patch.multiple(
                replay.cfg, TITLE_KEYWORDS=["analyst"], EXCLUDE_TITLE_KEYWORDS=["junior"], TECH_ANCHORS=[],
                USER_EXPERIENCE_YEARS={"jira": 3, "linux": 3}, RESUME_PROFILE_TEXT="Jira and Linux support.",
            ),
            patch.object(replay.monitor, "collect_sources", side_effect=AssertionError("unexpected collection")),
        ):
            result = replay.compare_titles(
                jobs, [" Solutions Support Engineer ", "solutions support engineer"],
                target_region="Brazil", now=datetime(2026, 12, 9, tzinfo=UTC),
            )
            self.assertEqual(replay.cfg.TITLE_KEYWORDS, ["analyst"])
        self.assertEqual(result["proposed"]["title_count"], 1)
        self.assertEqual(result["baseline"]["scored"], 1)
        self.assertEqual(result["proposed"]["scored"], 1)
        self.assertEqual([item["title"] for item in result["newly_scored"]], ["Solutions Support Engineer"])
        self.assertEqual([item["title"] for item in result["no_longer_scored"]], ["Financial Analyst"])
        self.assertEqual(result["newly_scored"][0]["previous_rejection"], "Outside target role scope")

    def test_blind_review_samples_unique_postings_in_reproducible_mixed_order(self):
        def scored(number, title, score):
            return posting(number, title) | {"description": str(score)}

        new = [scored(1, "Engineer", 5), scored(2, "Engineer", 70)]
        near = [scored(i, "Analyst", 25 if i % 2 else 39.9) for i in range(10, 30)]
        low = [scored(i, "Shared", 0 if i % 2 else 24.9) for i in range(30, 45)]
        excluded = [scored(90, "Shared", 40), scored(91, "Other", 0)]
        # A duplicate can be scored via a different copy in each run. Its best
        # score reaches the threshold, so it must not be sampled as a control.
        duplicate_copies = [scored(92, "Analyst", 60), scored(92, "Engineer", 20)]
        jobs = new + near + low + excluded + duplicate_copies + [new[0], near[0], low[0]]
        now = datetime(2026, 12, 9, tzinfo=UTC)
        key = replay.monitor.compute_posting_hash
        with (
            TemporaryDirectory(prefix="tmp_rovodev_", dir=Path(__file__).parent) as directory,
            patch.multiple(replay.cfg, TITLE_KEYWORDS=["analyst", "shared"], EXCLUDE_TITLE_KEYWORDS=[],
                           TECH_ANCHORS=[], MIN_FIT_PERCENT=40),
            patch.object(replay.monitor, "evaluate_job_fit", side_effect=lambda title, description, **kw: {
                "fit_percent": float(description),
            }),
            patch.object(
                replay.monitor, "assess_unique_postings", wraps=replay.monitor.assess_unique_postings,
            ) as assess,
        ):
            first, second = (Path(directory) / name for name in ("first.csv", "second.csv"))
            titles = ["engineer", "shared"]
            result = replay.compare_titles(jobs, titles, target_region="Brazil", now=now, blind_review=first)
            self.assertEqual(assess.call_count, 2)
            membership = result.pop("blind_review_sample")
            self.assertEqual(result, replay.compare_titles(jobs, titles, target_region="Brazil", now=now))
            rerun = replay.compare_titles(jobs[::-1], titles, target_region="Brazil", now=now, blind_review=second)
            self.assertEqual(membership, rerun["blind_review_sample"])
            self.assertEqual(first.read_bytes(), second.read_bytes())
            with first.open(encoding="utf-8", newline="") as handle:
                rows = list(csv.reader(handle))

        self.assertEqual(rows[0], ["posting_key", "company", "title", "location", "url", "label", "reason"])
        self.assertEqual(len(membership["25_to_threshold"]), 15)
        self.assertEqual(len(membership["under_25"]), 10)
        self.assertLessEqual(set(membership["25_to_threshold"]), set(map(key, near)))
        self.assertLessEqual(set(membership["under_25"]), set(map(key, low)))
        keys = [row[0] for row in rows[1:]]
        self.assertEqual(len(keys), 27)
        self.assertEqual(set(keys), set(map(key, new)) | set().union(*membership.values()))
        self.assertNotEqual(keys, sorted(keys))
        titles = [row[2] for row in rows[1:]]
        self.assertGreater(sum(a != b for a, b in zip(titles, titles[1:], strict=False)), 2)
        self.assertTrue(all(row[-2:] == ["", ""] for row in rows[1:]))

    def test_cli_writes_only_safe_review_fields_and_refuses_overwrite(self):
        job = posting(1, '+Engineer, "L2"', ' \t@Remote - Brazil\n"Latin America"') | {
            "company": "=Example Co", "url": "-example.test/apply", "published_dt": "2026-12-09T12:00:00+00:00",
        }
        captured = "2026-12-09T14:00:00+00:00"
        with (
            TemporaryDirectory(prefix="tmp_rovodev_", dir=Path(__file__).parent) as directory,
            patch.multiple(replay.cfg, TITLE_KEYWORDS=["analyst"], EXCLUDE_TITLE_KEYWORDS=[], TECH_ANCHORS=[]),
            patch.object(replay.cfg, "load_runtime_profile", return_value={"target_region": "Brazil"}),
            patch.object(replay.monitor, "collect_sources", side_effect=AssertionError("unexpected collection")),
            patch.object(
                replay.monitor, "assess_unique_postings", wraps=replay.monitor.assess_unique_postings,
            ) as assess,
        ):
            snapshot, profile, proposed, review = (
                Path(directory) / name for name in ("snapshot.json", "profile.json", "titles.json", "review.csv")
            )
            profile.write_text("{}", encoding="utf-8")
            proposed.write_text('["engineer"]', encoding="utf-8")
            snapshot.write_text(json.dumps({"captured_at": captured, "postings": [job]}), encoding="utf-8")
            argv = ["replay_titles", "--snapshot", str(snapshot), "--profile", str(profile),
                    "--proposed-titles", str(proposed), "--blind-review", str(review)]
            with patch("sys.argv", argv), redirect_stdout(io.StringIO()) as stdout:
                replay.main()
            self.assertEqual(assess.call_count, 2)
            self.assertTrue(all(call.kwargs["now"].isoformat() == captured for call in assess.call_args_list))
            report = json.loads(stdout.getvalue())
            self.assertEqual(report["captured_at"], captured)
            self.assertEqual(report["blind_review_sample"], {"25_to_threshold": [], "under_25": []})
            expected_key = replay.monitor.compute_posting_hash(job)
            self.assertEqual(report["newly_scored"][0]["posting_key"], expected_key)
            with review.open(encoding="utf-8", newline="") as handle:
                self.assertEqual(list(csv.DictReader(handle)), [{
                    "posting_key": expected_key, "company": "'=Example Co", "title": "'" + job["title"],
                    "location": "'" + job["location"], "url": "'-example.test/apply", "label": "", "reason": "",
                }])

            original = review.read_bytes()
            with (patch("sys.argv", argv), redirect_stdout(io.StringIO()) as stdout,
                  redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc):
                replay.main()
            self.assertEqual(exc.exception.code, 2)
            self.assertEqual(stdout.getvalue(), "")
            self.assertEqual(review.read_bytes(), original)

            with patch("sys.argv", argv[:-2]), redirect_stdout(io.StringIO()) as stdout:
                replay.main()
            del report["blind_review_sample"]
            self.assertEqual(json.loads(stdout.getvalue()), report)
