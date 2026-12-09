import json
from urllib.parse import parse_qs, urlsplit
from unittest import TestCase
from unittest.mock import patch

import requests

import job_monitor as jm


def response(payload=None, *, status=200, raw=None):
    reply = requests.Response()
    reply.status_code = status
    reply._content = raw if raw is not None else json.dumps(payload).encode()
    return reply


def smart_row(posting_id, title="Support Engineer"):
    return {"id": posting_id, "name": title, "location": {"city": "São Paulo", "country": "BR", "remote": True}}


def workday_row(path, title="Support Engineer"):
    return {"externalPath": f"/job/{path}", "title": title, "locationsText": "Remote Brazil"}


class EnterprisePaginationTests(TestCase):
    def test_smartrecruiters_advances_offset_and_keeps_first_metadata(self):
        with patch.object(jm, "safe_get", side_effect=[
            response({"content": [smart_row(1)], "totalFound": 101}),
            response({"content": [smart_row(1, "Changed"), smart_row(2)], "totalFound": 101}),
        ]) as get:
            jobs = jm.fetch_smartrecruiters("example")
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0], {
            "source": "SmartRecruiters", "company": "Example", "title": "Support Engineer",
            "location": "Remote São Paulo BR", "description": "Support Engineer Remote São Paulo BR",
            "url": "https://jobs.smartrecruiters.com/example/1", "published_dt": None,
        })
        queries = []
        for call in get.call_args_list:
            url = urlsplit(call.args[0])
            self.assertEqual(url.hostname, "api.smartrecruiters.com")
            self.assertEqual(url.path, "/v1/companies/example/postings")
            self.assertEqual(call.kwargs["ats"], "smartrecruiters")
            queries.append(parse_qs(url.query))
        self.assertEqual(queries, [{"limit": ["100"], "offset": ["0"]}, {"limit": ["100"], "offset": ["100"]}])
        self.assertEqual((jobs.pages, jobs.pagination_stop, jobs.errors), (2, "total_reached", 0))

    def test_smartrecruiters_caps_at_three_pages(self):
        with patch.object(jm, "safe_get", side_effect=[
            response({"content": [smart_row(i)], "totalFound": 900}) for i in range(3)
        ]) as get:
            jobs = jm.fetch_smartrecruiters("example")
        self.assertEqual(get.call_count, 3)
        self.assertEqual(parse_qs(urlsplit(get.call_args.args[0]).query)["offset"], ["200"])
        self.assertEqual((len(jobs), jobs.pages, jobs.pagination_stop), (3, 3, "page_cap"))

    def test_smartrecruiters_stops_on_empty_repeated_or_failed_page(self):
        for label, second, pages, errors in (
            ("empty_page", response({"content": [], "totalFound": 800}), 2, 0),
            ("repeated_page", response({"content": [smart_row(1, "Changed")], "totalFound": 800}), 2, 0),
            ("request_error", None, 1, 1),
            ("http_503", response(status=503), 1, 1),
            ("invalid_page", response(raw=b"not-json"), 1, 1),
        ):
            with self.subTest(stop=label), patch.object(jm, "safe_get", side_effect=[
                response({"content": [smart_row(1)], "totalFound": 800}), second,
            ]) as get:
                jobs = jm.fetch_smartrecruiters("example")
                self.assertEqual(get.call_count, 2)
                self.assertEqual([job["title"] for job in jobs], ["Support Engineer"])
                self.assertEqual((jobs.pages, jobs.pagination_stop, jobs.errors), (pages, label, errors))

    def test_workday_paginates_each_search_and_dedups_across_searches(self):
        ep = jm.cfg.WORKDAY_ENDPOINTS[0]
        with patch.object(jm.SESSION, "post", side_effect=[
            response({"jobPostings": [workday_row(1)], "total": 21}),
            response({"jobPostings": [workday_row(1, "Changed"), workday_row(2)], "total": 21}),
            response({"jobPostings": [workday_row(1)], "total": 21}),
            response({"jobPostings": [workday_row(3)], "total": 21}),
        ]) as post:
            jobs = jm.fetch_workday(ep, ("engineer", "support"))
        self.assertEqual([job["url"] for job in jobs], [f"{ep['base']}/job/{i}" for i in (1, 2, 3)])
        self.assertEqual(jobs[0], {
            "source": "Workday", "company": ep["company"], "title": "Support Engineer",
            "location": "Remote Brazil", "description": "Support Engineer Remote Brazil",
            "url": ep["base"] + "/job/1", "published_dt": None,
        })
        for call, (search, offset) in zip(post.call_args_list, [
            ("engineer", 0), ("engineer", 20), ("support", 0), ("support", 20),
        ], strict=True):
            self.assertEqual(call.args, (ep["url"],))
            self.assertEqual(call.kwargs["json"], {
                "appliedFacets": {}, "limit": 20, "offset": offset, "searchText": search,
            })
            self.assertEqual(call.kwargs["timeout"], 15)
            self.assertFalse(call.kwargs["allow_redirects"])
            self.assertTrue(call.kwargs["host_policy"](urlsplit(ep["url"]).hostname))
            self.assertFalse(call.kwargs["host_policy"]("other.wd1.myworkdayjobs.com"))
        self.assertEqual((jobs.pages, jobs.pagination_stop, jobs.errors), (4, "total_reached", 0))

    def test_workday_reports_failures_without_losing_earlier_rows(self):
        ep = jm.cfg.WORKDAY_ENDPOINTS[0]
        for label, second, pages, errors, message in (
            ("empty_page", response({"jobPostings": [], "total": 80}), 2, 0, None),
            ("repeated_page", response({"jobPostings": [workday_row(1)], "total": 80}), 2, 0, None),
            ("request_error", requests.Timeout("secret"), 1, 1, "request failed (Timeout)"),
            ("http_307", response(status=307), 1, 1, "returned HTTP 307"),
            ("invalid_page", response({"jobPostings": None, "total": 80}), 1, 1, "unexpected posting data"),
        ):
            with self.subTest(stop=label), patch.object(jm.SESSION, "post", side_effect=[
                response({"jobPostings": [workday_row(1)], "total": 80}), second,
            ]) as post, patch.object(jm.logger, "warning") as warning:
                jobs = jm.fetch_workday(ep, "s" * 202)
                self.assertEqual(post.call_count, 2)
                self.assertEqual(post.call_args.kwargs["json"]["searchText"], "s" * 200)
                self.assertEqual(len(jobs), 1)
                self.assertEqual((jobs.pages, jobs.pagination_stop, jobs.errors), (pages, label, errors))
                if message:
                    self.assertIn(message, warning.call_args.args[0] % warning.call_args.args[1:])
                else:
                    warning.assert_not_called()

    def test_workday_failure_stops_only_its_title_search(self):
        ep = jm.cfg.WORKDAY_ENDPOINTS[0]
        with (
            patch.object(jm.SESSION, "post", side_effect=[
                response({"jobPostings": [workday_row(1)], "total": 100}),
                response({"jobPostings": [workday_row(2), None], "total": 100}),
                response({"jobPostings": [workday_row(3)], "total": 1}),
            ]) as post,
            self.assertLogs(jm.logger, "WARNING") as logs,
        ):
            jobs = jm.fetch_workday(ep, ("engineer", "support"))
        self.assertEqual([job["url"] for job in jobs], [f"{ep['base']}/job/{i}" for i in (1, 2, 3)])
        self.assertEqual([call.kwargs["json"]["offset"] for call in post.call_args_list], [0, 20, 0])
        self.assertEqual((jobs.pages, jobs.pagination_stop, jobs.errors), (3, "invalid_page", 1))
        self.assertIn("returned unexpected posting data", logs.output[0])

    def test_workday_company_budget_paginates_only_first_12_normalized_searches(self):
        ep = jm.cfg.WORKDAY_ENDPOINTS[0]
        titles = ["", "  Role  0 ", "role 0", *(f"role {i}" for i in range(1, 70))]
        with patch.object(jm.cfg, "TITLE_KEYWORDS", titles), patch.object(jm.cfg, "WORKDAY_ENDPOINTS", [ep]):
            (label, fetch, args), = (task for task in jm.iter_source_tasks({}) if task[0] == "Workday")
        self.assertEqual(label, "Workday")

        def reply(_url, *, json, **_kwargs):
            index = int(json["searchText"].split()[-1])
            return response({"jobPostings": [workday_row(f"{index}-{json['offset']}")], "total": 90})

        with patch.object(jm.SESSION, "post", side_effect=reply) as post:
            jobs = fetch(*args)
        self.assertEqual(post.call_count, 36)
        self.assertEqual(post.call_args_list[0].kwargs["json"]["searchText"], "Role 0")
        self.assertEqual(post.call_args.kwargs["json"]["searchText"], "role 11")
        self.assertEqual([call.kwargs["json"]["offset"] for call in post.call_args_list], [0, 20, 40] * 12)
        self.assertEqual((len(jobs), jobs.pages, jobs.pagination_stop), (36, 36, "page_cap"))

    def test_missing_total_keeps_rows_without_guessing_an_offset(self):
        ep = jm.cfg.WORKDAY_ENDPOINTS[0]
        with patch.object(jm.SESSION, "post", return_value=response({"jobPostings": [workday_row(1)]})) as post:
            jobs = jm.fetch_workday(ep)
        post.assert_called_once()
        self.assertEqual((len(jobs), jobs.pages, jobs.pagination_stop, jobs.errors), (1, 1, "no_total", 0))
