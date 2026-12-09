import unittest
from datetime import UTC, datetime
from unittest.mock import patch

from matching_evaluation import replay_titles as replay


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
