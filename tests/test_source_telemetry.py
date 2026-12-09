import json
import unittest
from collections.abc import Callable, Sequence
from unittest.mock import patch

import requests

import job_monitor as jm


def response(body: str = "", status: int = 200) -> requests.Response:
    result = requests.Response()
    result.status_code = status
    result.encoding = "utf-8"
    result._content = body.encode()
    return result


def collect(
    label: str,
    fetch: Callable[..., jm.SourceJobs],
    args: list[tuple],
    replies: Sequence[requests.Response | None],
) -> tuple[list[dict], jm.SourceHealth]:
    with (
        patch.object(jm, "iter_source_tasks", return_value=[(label, fetch, item) for item in args]),
        patch.object(jm.cfg, "MAX_WORKERS", 1),
        patch.object(jm, "safe_get", side_effect=replies) as get,
    ):
        jobs, health = jm.collect_sources({})
    if get.call_count != len(replies):
        raise AssertionError(f"Expected {len(replies)} fetches, got {get.call_count}")
    return jobs, health[label]


class SourceTelemetryTests(unittest.TestCase):
    def test_greenhouse_distinguishes_empty_from_failure(self) -> None:
        for reply, reason in (
            (response('{"jobs": []}'), None),
            (response("private response text", 404), "http_404"),
            (None, "transport"),
            (response("private invalid JSON"), "invalid_payload"),
            (response('{"jobs": {}}'), "invalid_payload"),
            (response('{"jobs": ["invalid row"]}'), "invalid_payload"),
        ):
            with self.subTest(reason=reason):
                jobs, metrics = collect("Greenhouse", jm.fetch_greenhouse, [("public-board",)], [reply])
                self.assertEqual(jobs, [])
                self.assertEqual(metrics["collection_status"], "unavailable" if reason else "complete")
                self.assertEqual(metrics["jobs"], 0)
                self.assertEqual(metrics["errors"], int(reason is not None))
                self.assertEqual(metrics["failure_counts"], {reason: 1} if reason else {})
                self.assertEqual(metrics.get("board_failures", []),
                                 [{"slug": "public-board", "status": reason}] if reason else [])
                self.assertNotIn("private", json.dumps(metrics))

    def test_greenhouse_invalid_date_retains_posting_and_description_categories(self) -> None:
        reply = response(json.dumps({"jobs": [
            {"id": 1, "title": "Engineer", "content": "<p>Build things</p>", "updated_at": "invalid date"},
            {"id": 2, "title": "Analyst", "content": "<p> </p>"},
        ]}))
        jobs, metrics = collect("Greenhouse", jm.fetch_greenhouse, [("public-board",)], [reply])
        self.assertEqual([job["posting_id"] for job in jobs], ["1", "2"])
        self.assertIsNone(jobs[0]["published_dt"])
        self.assertEqual(metrics["collection_status"], "partial")
        self.assertEqual(metrics["errors"], 1)
        self.assertEqual(metrics["failure_counts"], {"invalid_date": 1})
        self.assertEqual(metrics["description_counts"], {"description": 1, "title_location_only": 0, "missing": 1})

        _, enterprise = collect("SmartRecruiters", jm.fetch_smartrecruiters, [("public-board",)], [
            response('{"content": [{"id": 3, "name": "Engineer"}], "totalFound": 1}'),
        ])
        self.assertEqual(enterprise["description_counts"], {"description": 0, "title_location_only": 1, "missing": 0})

    def test_any_valid_empty_board_makes_other_board_failures_partial_and_redacted(self) -> None:
        args = [("empty-board",), ("/query?private-value",)] + [(f"public-board-{i:02}",) for i in range(12)]
        _, metrics = collect("Greenhouse", jm.fetch_greenhouse, args, [
            response('{"jobs": []}'), response(status=404), *[response(status=404)] * 12,
        ])
        self.assertEqual((metrics["collection_status"], metrics["jobs"], metrics["errors"]), ("partial", 0, 13))
        self.assertEqual(metrics["failure_counts"], {"http_404": 13})
        self.assertEqual(len(metrics["board_failures"]), 10)
        self.assertNotIn("private-value", json.dumps(metrics))

    def test_gupy_earlier_failure_is_not_overwritten_by_normal_empty_query(self) -> None:
        terms = ("private-first", "private-second")
        for replies in ([response(status=503), response()], [response(), response(status=503)]):
            with self.subTest(first_status=replies[0].status_code):
                jobs, metrics = collect("Gupy", jm.fetch_gupy, [(terms,)], replies)
                self.assertEqual(jobs, [])
                self.assertEqual(metrics["collection_status"], "partial")
                self.assertEqual(metrics["failure_counts"], {"http_503": 1})
                self.assertEqual(metrics["pagination_stops"], {"http_503": 1, "empty_page": 1})
                self.assertNotIn("private", json.dumps(metrics))
        with patch.object(jm, "safe_get", side_effect=[response(status=503), response()]):
            result = jm.fetch_gupy(terms)
        self.assertEqual(result.query_stops, {1: "http_503", 2: "empty_page"})
        self.assertEqual(result.pagination_stop, "http_503")
        with patch.object(jm, "safe_get", return_value=response()):
            single = jm.fetch_gupy(terms[0])
        self.assertEqual(single.pagination_stop, "empty_page")

    def test_known_query_cap_is_partial_even_without_results(self) -> None:
        with patch.object(jm.cfg, "GUPY_QUERY_LIMIT", 1):
            jobs, metrics = collect("Gupy", jm.fetch_gupy, [(('first', 'second'),)], [response()])
        self.assertEqual(jobs, [])
        self.assertEqual((metrics["collection_status"], metrics["errors"]), ("partial", 0))
        self.assertEqual(metrics["pagination_stops"], {"query_cap": 1, "empty_page": 1})
