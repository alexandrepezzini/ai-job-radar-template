import unittest
from datetime import UTC, datetime
from unittest.mock import Mock, patch

import job_monitor as jm


class PostingIdentityTests(unittest.TestCase):
    def setUp(self):
        self.posting = {"company": "Example", "title": "Engineer", "location": "Remote India"}

    def key(self, **fields):
        return jm.compute_posting_hash({**self.posting, **fields})

    def test_native_board_id_matches_known_hosted_urls_and_is_board_scoped(self):
        response = Mock(status_code=200)
        response.json.return_value = {"jobs": [{"id": 123, "title": "Engineer", "absolute_url":
                                                 "https://example.test/position"}]}
        with patch.object(jm, "safe_get", return_value=response):
            native, = jm.fetch_greenhouse("board-a")
        key = jm.compute_posting_hash(native)
        self.assertEqual(key, self.key(url="https://job-boards.greenhouse.io/board-a/jobs/123?gh_src=x"))
        self.assertEqual(key, self.key(url="https://boards.greenhouse.io/board-a/jobs/123/"))
        self.assertNotEqual(key, self.key(url="https://boards.greenhouse.io/board-b/jobs/123"))
        self.assertNotEqual(key, self.key(url="https://boards.greenhouse.io/board-a/jobs/456"))

    def test_url_keeps_identity_query_parameters_and_ignores_tracking(self):
        key = self.key(url="https://EXAMPLE.test:443/careers/?req=007&team=support#details")
        self.assertEqual(key, self.key(url="https://example.test/careers?team=support&utm_source=feed&req=007"))
        self.assertNotEqual(key, self.key(url="https://example.test/careers?team=support&req=008"))
        self.assertNotEqual(key, self.key(url="https://example.test/careers?team=support&req=007&ref=another"))
        self.assertNotEqual(self.key(url="https://example.test/jobs?req=1&req=2"),
                            self.key(url="https://example.test/jobs?req=2&req=1"))

    def test_generic_url_identity_uses_company_title_and_location(self):
        key = self.key(url="https://example.test/careers?utm_source=feed")
        self.assertEqual(key, self.key(url="https://example.test/search/all", generic_url=True))
        self.assertNotEqual(key, self.key(url="https://example.test/careers", location="Remote Brazil"))
        self.assertNotEqual(key, self.key(url="https://example.test/careers", title="Senior Engineer"))

    def test_historic_seen_copy_also_suppresses_renamed_copy(self):
        first = {**self.posting, "url": "https://example.test/jobs/1"}
        renamed = {**first, "title": "Renamed Engineer"}
        historic: dict[str, object] = {jm.compute_job_hash(first["company"], first["title"]): {}}
        for jobs in ([renamed, first], [first, renamed]):
            with (
                self.subTest(jobs=jobs),
                patch.object(jm, "passes_mandatory_filters", return_value=(True, "Not disclosed")),
                patch.object(jm, "evaluate_job_fit", return_value={"fit_percent": 80}),
            ):
                selected, _, _ = jm.assess_unique_postings(
                    jobs, resume_text="fixture", target_region="India", now=datetime.now(UTC), seen=historic,
                )
                self.assertEqual(selected, {})

    def test_replacement_does_not_move_identity_and_equal_copies_keep_first(self):
        first = {**self.posting, "url": "https://example.test/jobs/1", "description": "thin"}
        second = {**first, "url": "https://example.test/jobs/2"}
        better = {**first, "description": "SQL support requirements"}
        tie = {**better, "url": better["url"] + "?utm_source=feed"}
        jobs = [first, second, better, tie]
        with (
            patch.object(jm, "passes_mandatory_filters", return_value=(True, "Not disclosed")),
            patch.object(jm, "evaluate_job_fit", return_value={"fit_percent": 80}) as fit,
        ):
            selected, duplicates, malformed = jm.assess_unique_postings(
                jobs, resume_text="fixture", target_region="India", now=datetime.now(UTC),
            )
        self.assertEqual([posting.job for posting in selected.values()], [better, second])
        self.assertEqual((duplicates, malformed, fit.call_count), (2, 0, 3))
