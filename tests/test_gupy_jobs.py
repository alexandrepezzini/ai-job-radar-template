import json
import unittest
from datetime import date
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import requests

import config as cfg
import job_monitor as jm


TENANT = "https://acme.gupy.io"


def response(body="", status=200):
    result = requests.Response()
    result.status_code = status
    result.encoding = "utf-8"
    result._content = body.encode("utf-8")
    return result


def next_page(*rows, extra="", pagination=None):
    page_props = {"initialJobList": {"data": rows, "pagination": pagination}}
    payload = json.dumps({"props": {"pageProps": page_props}}).replace("<", r"\u003c")
    return response(f'<script type="application/json" id="__NEXT_DATA__">{payload}</script>{extra}')


def posting(job_id, **fields):
    return {"jobUrl": f"{TENANT}/job/{job_id}", "name": "Support Engineer", **fields}


def anchor(job_id):
    return f'<a href="{TENANT}/job/{job_id}">Open role</a>'


class GupyJobsTests(unittest.TestCase):
    def test_query_budget_prefers_roles_and_bilingual_variants(self):
        titles = ["Senior Technical Support Engineer", "technical support engineer", "Analista de Segurança",
                  "Engenheira de Plataforma", "C++ Developer", "Customer Success Manager", "QA"]
        terms = cfg.gupy_search_terms(titles)
        self.assertEqual(len(terms), cfg.GUPY_QUERY_LIMIT)
        self.assertEqual(len(terms), len(set(terms)))
        for term in ("technical support engineer", "analista de segurança", "engenheira de plataforma",
                     "suporte técnico", "cybersecurity", "c++ developer"):
            self.assertIn(term, terms)
        self.assertNotIn("senior", terms)
        self.assertEqual(cfg.gupy_search_terms(["QA"])[0], "qa")
        self.assertEqual(cfg.gupy_search_terms([]), [])

    def test_configured_queries_share_one_fetch_task(self):
        terms = ["technical support", "suporte técnico"]
        with patch.object(cfg, "GUPY_SHORT_QUERIES", terms):
            tasks = [(f, args) for label, f, args in jm.iter_source_tasks({}) if label == "Gupy"]
        self.assertEqual(tasks, [(jm.fetch_gupy, (tuple(terms),))])

    def test_ssr_uses_structured_content_and_only_explicit_geo_and_dates(self):
        page = next_page(
            posting(1, description="<p>Required qualifications</p><p>Linux &amp; SQL</p><script>hidden</script>",
                    careerPageName="Acme &amp; Co", isRemoteWork=True, city="São Paulo", state="SP", country="BR",
                    publishedDate="2026-11-30T00:00:00Z"),
            posting(2, description="Brasil", workplaceType="hybrid", isRemoteWork=True, location="São Paulo, Brasil",
                    publishedDate="yesterday", createdAt="2026-11-28"),
            posting(3, description="Runbooks", workplaceType="remote", location="Canada Only", datePosted="2026-02-31"),
            posting(4, description="Runbooks", isRemoteWork=True),
            posting(5, description="Runbooks", city="Curitiba", state="PR"),
        )
        with patch.object(jm, "safe_get", return_value=page) as get:
            jobs = jm.fetch_gupy("suporte técnico")
        self.assertEqual(get.call_count, 1)
        self.assertEqual(jobs.errors, 0)
        self.assertEqual(jobs[0]["description"], "Required qualifications\nLinux & SQL")
        self.assertEqual(jobs[0]["company"], "Acme & Co")
        self.assertEqual(jobs[0]["published_dt"].date(), date(2026, 11, 30))
        self.assertEqual([j["location"] for j in jobs], [
            "Remote - São Paulo, SP, Brazil", "Hybrid - São Paulo, Brasil", "Remote - Canada Only", "Remote",
            "Curitiba, PR",
        ])
        self.assertTrue(all(j["published_dt"] is None for j in jobs[1:]))
        url = urlsplit(get.call_args.args[0])
        self.assertEqual((url.scheme, url.netloc, url.path), ("https", "portal.gupy.io", "/vagas"))
        self.assertEqual(parse_qs(url.query), {"searchTerm": ["suporte técnico"], "workplaceType": ["remote"]})

    def test_paginated_listings_deduplicate_and_stop_at_exhaustion(self):
        first = next_page(posting(1), pagination={"total": 24, "limit": 12, "offset": 0})
        second = next_page(
            posting(1, jobUrl=f"{TENANT}/job/1/?ref=x", description="Filled from page two"),
            posting(2, description="On page two"), pagination={"total": 24, "limit": 12, "offset": 12},
        )
        with patch.object(jm, "safe_get", side_effect=[first, second]) as get:
            jobs = jm.fetch_gupy("suporte técnico")
        self.assertEqual(jobs.errors, 0)
        self.assertEqual([j["url"] for j in jobs], [f"{TENANT}/job/1", f"{TENANT}/job/2"])
        self.assertEqual([j["description"] for j in jobs], ["Filled from page two", "On page two"])
        expected = {"searchTerm": ["suporte técnico"], "workplaceType": ["remote"]}
        self.assertEqual([parse_qs(urlsplit(c.args[0]).query) for c in get.call_args_list], [
            expected, {**expected, "page": ["2"]},
        ])
        for call in get.call_args_list:
            self.assertEqual(call.kwargs, {"headers": {"Accept": "text/html"}, "ats": "gupy", "same_origin": True})

    def test_pagination_stops_when_page_has_no_new_canonical_urls(self):
        first = next_page(posting(1, description="First"), pagination={"total": 100, "limit": 12, "offset": 0})
        for cards in ((), (posting(1, jobUrl=f"{TENANT}/job/1/?ref=repeat"),)):
            with self.subTest(cards=cards):
                second = next_page(*cards, pagination={"total": 100, "limit": 12, "offset": 12})
                with patch.object(jm, "safe_get", side_effect=[first, second]) as get:
                    jobs = jm.fetch_gupy("support")
                self.assertEqual(get.call_count, 2)
                self.assertEqual([j["url"] for j in jobs], [f"{TENANT}/job/1"])

    def test_invalid_pagination_never_schedules_followup(self):
        first = next_page(posting(1, description="First"), pagination={"total": 100, "limit": 12, "offset": 0})
        valid = {"total": 100, "limit": 12, "offset": 12}
        invalid_cases = (None, {}, *(
            {**valid, key: value} for key, value in (
                ("total", "100"), ("limit", True), ("limit", 0), ("limit", 6), ("offset", -1), ("offset", 0),
            )
        ))
        for metadata in invalid_cases:
            with self.subTest(metadata=metadata):
                second = next_page(posting(2, description="Second"), pagination=metadata)
                with patch.object(jm, "safe_get", side_effect=[first, second]) as get:
                    jobs = jm.fetch_gupy("support")
                self.assertEqual(get.call_count, 2)
                self.assertEqual([j["url"] for j in jobs], [f"{TENANT}/job/1", f"{TENANT}/job/2"])

    def test_page_failure_keeps_prior_jobs_and_stops_paging_that_query(self):
        first = next_page(posting(1, description="First"), pagination={"total": 100, "limit": 12, "offset": 0})
        other = next_page(posting(2, description="Other query"))
        with patch.object(jm, "safe_get", side_effect=[first, response(status=503), other]) as get:
            jobs = jm.fetch_gupy(("support", "suporte"))
        self.assertEqual(jobs.errors, 1)
        self.assertEqual(len(jobs), 2)
        requested_pages = [parse_qs(urlsplit(c.args[0]).query).get("page") for c in get.call_args_list]
        self.assertEqual(requested_pages, [None, ["2"], None])

    def test_page_query_and_shared_detail_budgets_are_bounded(self):
        queries = tuple(f"role {i}" for i in range(10))
        listings = [
            next_page(*(posting(q * 100 + p * 25 + i) for i in range(25)),
                      pagination={"total": 100, "limit": 25, "offset": p * 25})
            for q in range(8) for p in range(3)
        ]
        with patch.object(jm, "safe_get", side_effect=[*listings, *[response(status=404)] * 12]) as get:
            jobs = jm.fetch_gupy(queries)
        self.assertEqual(len(jobs), 480)
        self.assertEqual(jobs.errors, 12)
        self.assertEqual(get.call_count, 36)
        self.assertEqual([parse_qs(urlsplit(c.args[0]).query).get("page") for c in get.call_args_list[:24]],
                         [None, ["2"], ["3"]] * 8)
        self.assertEqual([c.args[0] for c in get.call_args_list[24:]], [f"{TENANT}/job/{i}" for i in range(12)])

    def test_all_listings_are_read_before_details_and_duplicates_fetched_once(self):
        listings = [next_page(posting(1), posting(2), extra=anchor(3)), next_page(
            posting(1, jobUrl=f"{TENANT}/job/1/?ref=x#fragment", description="Already complete"),
            posting(2, jobUrl=f"{TENANT}/job/2?ref=x", isRemoteWork=True, location="Brasil"),
            extra=anchor(3),
        )]
        detail = response('<main><h1>Support Engineer</h1><p>Posting body only</p></main><footer>Noise</footer>')
        with patch.object(jm, "safe_get", side_effect=[*listings, detail, detail]) as get:
            jobs = jm.fetch_gupy(("support", "suporte", "support"))
        self.assertEqual([j["description"] for j in jobs], [
            "Already complete", "Support Engineer\nPosting body only", "Support Engineer\nPosting body only",
        ])
        self.assertEqual([j["location"] for j in jobs], ["", "Remote - Brasil", ""])
        self.assertEqual([call.args[0] for call in get.call_args_list[2:]], [f"{TENANT}/job/2", f"{TENANT}/job/3"])
        self.assertTrue(all(call.kwargs["ats"] == "gupy" and call.kwargs["same_origin"]
                            for call in get.call_args_list))

    def test_fallback_validates_urls_and_prefers_matching_jobposting_jsonld(self):
        hrefs = [f"{TENANT}.evil.test/job/1", f"https://evil.test/?url={TENANT}/job/2", f"{TENANT}/job/3/extra",
                 "https://bad@acme.gupy.io/job/4", "https://acme.gupy.io:8443/job/5", "//acme.gupy.io/job/6",
                 "http://acme.gupy.io/job/7", "https://deep.acme.gupy.io/job/8"]
        rows = [posting(9, jobUrl=f"{TENANT}/job/9.evil", description="Reject path")]
        bad_links = "".join(f'<a href="{href}">Ignore</a>' for href in hrefs)
        listing = next_page(*rows, extra=bad_links + anchor(10))
        payload = json.dumps({"@graph": [
            {"@type": "WebPage", "description": "Website marketing"},
            {"@type": "JobPosting", "url": f"{TENANT}/job/999", "description": "Unrelated posting"},
            {"@type": "JobPosting", "url": f"{TENANT}/job/10", "title": "Technical Support",
             "hiringOrganization": {"name": "Acme Ltd"}, "description": "<p>Troubleshoot APIs</p>",
             "jobLocationType": "TELECOMMUTE", "applicantLocationRequirements": {"name": "Latin America"},
             "jobLocation": {"address": {"addressCountry": "US"}}, "datePosted": "2026-12-01"},
        ]})
        detail = response(f'<h1>Fallback title</h1><script type="application/ld+json">{payload}</script>')
        with patch.object(jm, "safe_get", side_effect=[listing, detail]) as get:
            jobs = jm.fetch_gupy("support")
        self.assertEqual(get.call_count, 2)
        self.assertEqual(jobs[0], {
            "source": "Gupy", "title": "Technical Support", "url": f"{TENANT}/job/10", "company": "Acme Ltd",
            "description": "Troubleshoot APIs", "location": "Remote - Latin America",
            "published_dt": jm.datetime(2026, 12, 1),
        })

    def test_detail_cannot_replace_an_explicit_listing_region(self):
        listing = next_page(posting(1, isRemoteWork=True, location="Canada Only"))
        payload = json.dumps({"@type": "JobPosting", "description": "Maintain APIs", "jobLocationType": "TELECOMMUTE",
                              "jobLocation": {"address": {"addressCountry": "BR"}}})
        detail = response(f'<script type="application/ld+json">{payload}</script>')
        with patch.object(jm, "safe_get", side_effect=[listing, detail]):
            jobs = jm.fetch_gupy("support")
        self.assertEqual(jobs[0]["location"], "Remote - Canada Only")
        self.assertEqual(jobs[0]["description"], "Maintain APIs")

    def test_recovers_a_standalone_link_when_ssr_is_malformed(self):
        listing = response(f'<script id="__NEXT_DATA__">["{TENANT}/job/6", invalid]</script>')
        detail = response('<h1>Support Engineer</h1><p>Role details</p>')
        with patch.object(jm, "safe_get", side_effect=[listing, detail]) as get:
            jobs = jm.fetch_gupy("support")
        self.assertEqual(get.call_count, 2)
        self.assertEqual(jobs[0]["url"], f"{TENANT}/job/6")
        self.assertEqual(jobs[0]["location"], "")
        self.assertIsNone(jobs[0]["published_dt"])

    def test_cross_origin_detail_redirect_is_never_followed(self):
        listing = next_page(posting(1))
        redirect = response(status=302)
        redirect.headers["Location"] = "https://different.gupy.io/job/1"
        with (
            patch.object(jm._PUBLIC_CLIENT, "_send", side_effect=[listing, redirect]) as send,
            patch.object(jm.time, "sleep"),
        ):
            jobs = jm.fetch_gupy("support")
        self.assertEqual(send.call_count, 2)
        self.assertEqual(jobs.errors, 1)
        self.assertEqual(jobs[0]["title"], "Support Engineer")
        self.assertEqual(jobs[0]["description"], "")

    def test_malformed_listing_and_failed_details_stay_bounded(self):
        broken = '<script id="__NEXT_DATA__">{</script>'
        listing = response(broken + "".join(anchor(i) for i in range(30)))
        queries = tuple(f"role {i}" for i in range(20))
        with patch.object(jm, "safe_get", side_effect=[listing] * 8 + [response(status=404)] * 12) as get:
            jobs = jm.fetch_gupy(queries)
        self.assertEqual(len(jobs), 0)
        self.assertEqual(jobs.errors, 12)
        self.assertEqual(get.call_count, 20)
        self.assertEqual(len({c.args[0] for c in get.call_args_list}), 20)


if __name__ == "__main__":
    unittest.main()
