import json
import unittest
from collections import Counter
from datetime import UTC, datetime
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import requests

import job_monitor as jm


def response(payload=None, *, status=200, raw=None):
    result = requests.Response()
    result.status_code = status
    result._content = (json.dumps(payload) if raw is None else raw).encode()
    return result


def page(rows, cursor=None):
    return response({"jobs": rows, "nextCursor": cursor})


def jobicy(n, **overrides):
    return {
        "id": n, "jobTitle": f"Role {n}", "companyName": "Acme", "jobGeo": "LATAM, Brazil",
        "url": f"https://jobicy.com/jobs/{n}-role", "jobDescription": "<p>Linux</p><p>Python &amp; SQL</p>",
        "pubDate": "2026-12-08T18:00:00Z", **overrides,
    }


def himalayas(n, **overrides):
    return {
        "title": f"Role {n}", "companyName": "Acme", "locationRestrictions": ["Brazil", "Mexico"],
        "guid": f"https://himalayas.app/companies/acme/jobs/{n}",
        "applicationLink": f"https://example.test/jobs/{n}", "description": "<p>Fully remote</p><p>Linux</p>",
        "pubDate": 1796752800, **overrides,
    }


FEEDS = (
    (jm.fetch_jobicy, jobicy, "jobicy", "jobicy.com", "/api/jobs", {"count": ["50"], "geo": ["latam"]}, 50),
    (jm.fetch_himalayas, himalayas, "himalayas", "himalayas.app", "/jobs/api", {"limit": ["20"]}, 20),
)


class RemoteFeedPaginationTests(unittest.TestCase):
    def test_paginates_with_encoded_cursor_and_deduplicates_by_provider_identity(self):
        cursor = "opaque+token/=?&geo=usa#fragment"
        for fetch, row, provider, host, path, first_query, _ in FEEDS:
            with self.subTest(provider=provider):
                field = "url" if provider == "jobicy" else "applicationLink"
                duplicate = row(1, **{field: "https://example.test/different-link"})
                responses = [page([row(1)], cursor), page([duplicate, row(2)])]
                with patch.object(jm, "safe_get", side_effect=responses) as get:
                    jobs = fetch()
                self.assertEqual((jobs.pages, jobs.pagination_stop, jobs.errors), (2, "no_cursor", 0))
                self.assertEqual([job["title"] for job in jobs], ["Role 1", "Role 2"])
                self.assertEqual(jobs[0]["url"], row(1)[field])
                self.assertEqual(get.call_count, 2)
                for index, request in enumerate(get.call_args_list):
                    url = urlsplit(request.args[0])
                    self.assertEqual((url.scheme, url.netloc, url.path, url.fragment), ("https", host, path, ""))
                    self.assertEqual(parse_qs(url.query), first_query if index == 0 else {
                        **first_query, "cursor": [cursor],
                    })
                    self.assertEqual(request.kwargs, {"ats": provider, "allow_redirects": False, "max_retries": 1})

    def test_preserves_location_description_and_actual_publication_times(self):
        with patch.object(jm, "safe_get", return_value=page([jobicy(1), jobicy(2, jobGeo="United States Only")])):
            jobs = jm.fetch_jobicy()
        self.assertEqual(jobs[0]["location"], "Remote - LATAM, Brazil")
        self.assertEqual(jobs[0]["description"], "Linux\nPython & SQL")
        self.assertEqual(jobs[0]["published_dt"], datetime(2026, 12, 8, 18, tzinfo=UTC))
        self.assertEqual(jobs[1]["location"], "Remote - United States Only")

        with patch.object(jm, "safe_get", return_value=page([
            himalayas(1), himalayas(2, applicationLink="", locationRestrictions=[], pubDate=None),
        ])):
            jobs = jm.fetch_himalayas()
        self.assertEqual(jobs[0]["location"], "Remote - Brazil, Mexico")
        self.assertEqual(jobs[0]["description"], "Fully remote\nLinux")
        self.assertEqual(jobs[0]["published_dt"], datetime(2026, 12, 8, 18, tzinfo=UTC))
        self.assertEqual(jobs[1]["url"], himalayas(2)["guid"])
        self.assertEqual(jobs[1]["location"], "Remote - Worldwide")
        self.assertIsNone(jobs[1]["published_dt"])

    def test_caps_page_count_and_rows_per_page(self):
        for fetch, row, provider, _, _, _, size in FEEDS:
            with self.subTest(provider=provider):
                responses = []
                expected_pages = 5 if provider == "himalayas" else 3
                for index in range(expected_pages):
                    first = index * (size + 1) + 1
                    responses.append(page([row(n) for n in range(first, first + size + 1)], f"next-{index}"))
                with patch.object(jm, "safe_get", side_effect=responses) as get:
                    jobs = fetch()
                self.assertEqual((get.call_count, jobs.pages, jobs.pagination_stop),
                                 (expected_pages, expected_pages, "page_cap"))
                self.assertEqual(len(jobs), size * expected_pages)

    def test_stops_on_repeated_cursor_or_replayed_page(self):
        for fetch, row, provider, *_ in FEEDS:
            for titles, second, why in (
                (["Role 1", "Role 2"], page([row(2)], "two"), "repeated_cursor"),
                (["Role 1"], page([row(1)], "three"), "repeated_page"),
            ):
                with (
                    self.subTest(provider=provider, stop=why),
                    patch.object(jm, "safe_get", side_effect=[page([row(1)], "two"), second]) as get,
                ):
                    jobs = fetch()
                self.assertEqual((get.call_count, jobs.pages, jobs.pagination_stop), (2, 2, why))
                self.assertEqual([job["title"] for job in jobs], titles)

    def test_preserves_earlier_jobs_when_second_page_is_empty_invalid_or_fails(self):
        for fetch, row, provider, *_ in FEEDS:
            for later, pages, why, errors in (
                (page([], "three"), 2, "empty_page", 0),
                (response({"jobs": {}}), 1, "invalid_page", 1),
                (response(raw="<html>not JSON</html>"), 1, "invalid_page", 1),
                (page([False, {}], "three"), 2, "invalid_page", 2),
                (response(status=429), 1, "http_429", 1),
                (response(status=403), 1, "http_403", 1),
                (None, 1, "request_error", 1),
            ):
                with (
                    self.subTest(provider=provider, stop=why),
                    patch.object(jm, "safe_get", side_effect=[page([row(1)], "two"), later]) as get,
                ):
                    jobs = fetch()
                self.assertEqual(get.call_count, 2)
                self.assertEqual([job["title"] for job in jobs], ["Role 1"])
                self.assertEqual((jobs.pages, jobs.pagination_stop, jobs.errors), (pages, why, errors))

    def test_does_not_retry_rate_limits_with_guarded_transport(self):
        for fetch, row, _, host, *_ in FEEDS:
            responses = [page([row(1)], "two"), response(status=429)]
            with (
                self.subTest(host=host),
                patch.object(jm, "RATE_LIMIT_STATS", Counter()),
                patch.object(jm, "_DOMAIN_LAST_CALL", {}),
                patch.object(jm.time, "sleep"),
                patch.object(jm._PUBLIC_CLIENT, "get", side_effect=responses) as get,
            ):
                jobs = fetch()
                self.assertEqual(jm.RATE_LIMIT_STATS[f"{host}:429"], 1)
            self.assertEqual((get.call_count, len(jobs), jobs.pages, jobs.errors), (2, 1, 1, 1))

    def test_rejects_malformed_cursors_and_does_not_discard_current_jobs(self):
        invalid_cursors: tuple[object, ...] = (
            True, 123, [], {"url": "https://example.test/jobs"}, " \t", "\ud800", "x" * 2049,
        )
        for fetch, row, provider, *_ in FEEDS:
            for cursor in invalid_cursors:
                with (
                    self.subTest(provider=provider, cursor_type=type(cursor).__name__),
                    patch.object(jm, "safe_get", return_value=page([row(1)], cursor)) as get,
                ):
                    jobs = fetch()
                self.assertEqual(get.call_count, 1)
                self.assertEqual([job["title"] for job in jobs], ["Role 1"])
                self.assertEqual((jobs.pages, jobs.pagination_stop, jobs.errors), (1, "invalid_cursor", 1))

    def test_handles_bad_dates_and_does_not_broaden_malformed_geography(self):
        for fetch, row, provider, *_ in FEEDS:
            field = "jobGeo" if provider == "jobicy" else "locationRestrictions"
            with (
                self.subTest(provider=provider),
                patch.object(jm, "safe_get", return_value=page([
                    row(1, **{field: {"unknown": "restriction"}}), row(2, pubDate="yesterday"), row(3),
                ])),
            ):
                jobs = fetch()
            self.assertEqual((len(jobs), jobs.errors), (2, 2))
            self.assertIsNone(jobs[0]["published_dt"])
            self.assertIsNotNone(jobs[1]["published_dt"])
