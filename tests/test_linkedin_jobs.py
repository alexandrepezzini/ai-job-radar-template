import unittest
from collections import Counter
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import requests

import job_monitor as jm
from outbound_https import USER_AGENT


ORIGIN = "https://www.linkedin.com"


def response(body="", *, status=200, location=None):
    result = requests.Response()
    result.status_code = status
    result.encoding = "utf-8"
    result._content = body.encode("utf-8")
    if location is not None:
        result.headers["Location"] = location
    return result


def card(job_id, title="Platform Engineer", *, href=None, location="", published=None):
    if href is None:
        href = f"{ORIGIN}/jobs/view/platform-engineer-{job_id}?trk=search#details"
    date = '<time>3 hours ago</time>' if published is None else f'<time datetime="{published}">3 hours ago</time>'
    return (
        f'<li><a class="base-card__full-link" href="{href}">Job</a>'
        f'<h3 class="base-search-card__title">{title}</h3>'
        '<h4 class="base-search-card__subtitle">Acme &amp; Co</h4>'
        f'<span class="job-search-card__location">{location}</span>{date}</li>'
    )


def detail(body):
    return response(f'<div class="show-more-less-html__markup">{body}</div>')


class LinkedInJobsTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(jm.cfg, "TITLE_KEYWORDS", ["platform engineer"]))
        self.enterContext(patch.object(jm.cfg, "EXCLUDE_TITLE_KEYWORDS", ["intern"]))

    def test_reads_two_pages_enriches_only_matching_titles_and_keeps_card_fallback(self):
        posted = datetime.now(UTC).date().isoformat()
        pages = [
            response(card(1, "Sales Manager") + card(2, "Platform Engineer Intern") + card(3, published=posted)),
            response(card(3, href="/jobs/view/different-slug-3") + card(4, location="United States Only")),
            detail("<p>Required qualifications</p><p>Python &amp; Linux</p><script>hidden</script>"),
            response(status=404),
        ]
        with patch.object(jm, "safe_get", side_effect=pages) as get:
            jobs = jm.fetch_linkedin('"Platform Engineer"', "India")
        self.assertEqual(len(jobs), 4)
        self.assertEqual(jobs.errors, 1)
        self.assertEqual(jobs[0]["location"], "Remote - India")
        self.assertEqual(jobs[2]["company"], "Acme & Co")
        self.assertEqual(jobs[2]["published_dt"].date().isoformat(), posted)
        self.assertIsNone(jobs[3]["published_dt"])
        self.assertEqual(jobs[2]["description"], "Required qualifications\nPython & Linux")
        self.assertEqual(jobs[3]["description"], "Platform Engineer Acme & Co Remote - United States Only")
        self.assertEqual(jobs[2]["url"], f"{ORIGIN}/jobs/view/3")
        self.assertFalse(jm.passes_mandatory_filters(
            jobs[3]["title"], jobs[3]["location"], jobs[3]["description"], target_region="India",
        )[0])
        urls = [urlsplit(call.args[0]) for call in get.call_args_list]
        for url, start in zip(urls[:2], ("0", "25"), strict=True):
            self.assertEqual(parse_qs(url.query), {
                "keywords": ['"Platform Engineer"'], "location": ["India"],
                "f_WT": ["2"], "f_TPR": ["r2592000"], "start": [start],
            })
        self.assertEqual([url.path.rsplit("/", 1)[-1] for url in urls[2:]], ["3", "4"])
        for call, url in zip(get.call_args_list, urls, strict=True):
            self.assertEqual((url.scheme, url.netloc), ("https", "www.linkedin.com"))
            self.assertEqual(call.kwargs["ats"], "linkedin")
            self.assertFalse(call.kwargs["allow_redirects"])
            self.assertEqual(call.kwargs["max_retries"], 1)

    def test_accepts_email_style_card_paths_without_requesting_the_original_links(self) -> None:
        cards = (
            card(12, "Sales Manager", href=f"{ORIGIN}/comm/jobs/view/12?trk=fixture")
            + card(12, "Sales Manager")
            + card(13, "Sales Manager", href="/comm/jobs/view/13?trk=fixture")
            + card(14, "Sales Manager", href="https://linkedin.com.evil.test/comm/jobs/view/14")
        )
        with patch.object(jm, "safe_get", side_effect=[response(cards), response(status=204)]) as get:
            jobs = jm.fetch_linkedin("platform", "India")
        self.assertEqual([job["url"] for job in jobs], [f"{ORIGIN}/jobs/view/12", f"{ORIGIN}/jobs/view/13"])
        self.assertEqual(get.call_count, 2)

    def test_rejects_bad_card_links_and_does_not_infer_dates(self):
        links = [
            "https://www.linkedin.com.evil.test/jobs/view/101",
            "https://evil.test/www.linkedin.com/jobs/view/102",
            "https://www.linkedin.com@evil.test/jobs/view/103",
            "https://evil.test@www.linkedin.com/jobs/view/104",
            "//evil.test/jobs/view/105",
            "http://www.linkedin.com/jobs/view/106",
            "https://www.linkedin.com:8443/jobs/view/107",
            "https://www.linkedin.com/jobs/view/foo/108",
        ]
        cards = "".join(card(i, href=link) for i, link in enumerate(links))
        cards += card(20, published="2026-02-31") + card(21, published="today")
        old = datetime.now(UTC) - timedelta(days=jm.cfg.MAX_JOB_AGE_DAYS + 2)
        cards += card(22, published=old.date().isoformat())
        with patch.object(jm, "safe_get", side_effect=[
            response(cards), response(status=204), detail("Description"), detail("Description"),
        ]) as get:
            jobs = jm.fetch_linkedin("platform", "India")
        self.assertEqual([job["url"] for job in jobs], [f"{ORIGIN}/jobs/view/{i}" for i in (20, 21, 22)])
        self.assertEqual([job["published_dt"] for job in jobs[:2]], [None, None])
        self.assertEqual(jobs[2]["published_dt"].date(), old.date())
        self.assertEqual(get.call_count, 4)

    def test_caps_detail_attempts_and_deduplicates_across_queries(self):
        pages = [
            response("".join(card(i) for i in range(1, 5))),
            response(card(5)),
            response(card(5) + "".join(card(i) for i in range(6, 12))),
            response(card(12)),
        ]
        with patch.object(jm, "safe_get", side_effect=pages + [response(status=404)] * 6) as get:
            jobs = jm.fetch_linkedin(("first", "second", "ignored"), "Japan")
        self.assertEqual(len(jobs), 12)
        self.assertEqual(jobs.errors, 6)
        self.assertEqual(get.call_count, 10)
        query_strings = [parse_qs(urlsplit(call.args[0]).query) for call in get.call_args_list[:4]]
        self.assertEqual([query["keywords"][0] for query in query_strings], ["first", "first", "second", "second"])
        self.assertTrue(all(query["location"] == ["Japan"] for query in query_strings))
        self.assertEqual(len({call.args[0] for call in get.call_args_list[4:]}), 6)

    def test_access_block_on_listing_retains_cards_and_stops_all_requests(self):
        for blocked in (response(status=403), response(status=429), response(status=999),
                        response(status=302, location="https://evil.test/"), response("<h1>Sign in</h1>")):
            with (
                self.subTest(status=blocked.status_code),
                patch.object(jm, "safe_get", side_effect=[response(card(1)), blocked]) as get,
            ):
                jobs = jm.fetch_linkedin(("first", "second"), "India")
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs.errors, 1)
            self.assertEqual(get.call_count, 2)

    def test_detail_redirect_or_challenge_stops_requests_and_preserves_cards(self):
        for blocked in (response(status=302, location="https://evil.test/"), response("<h1>Sign in</h1>")):
            with (
                self.subTest(status=blocked.status_code),
                patch.object(jm, "safe_get", side_effect=[
                    response(card(1) + card(2)), response(status=204), blocked,
                ]) as get,
            ):
                jobs = jm.fetch_linkedin("platform", "India")
            self.assertEqual((len(jobs), jobs.errors, get.call_count), (2, 1, 3))
            self.assertTrue(all(job["description"].endswith("Remote - India") for job in jobs))

    def test_rate_limit_on_first_listing_retains_http_status(self):
        for status in (429, 999):
            with (
                self.subTest(status=status),
                patch.object(jm, "RATE_LIMIT_STATS", Counter()),
                patch.object(jm.time, "sleep"),
                patch.object(jm._PUBLIC_CLIENT, "get", return_value=response(status=status)) as get,
            ):
                jobs = jm.fetch_linkedin(("first", "second"), "India")
                self.assertEqual(jm.RATE_LIMIT_STATS[f"www.linkedin.com:{status}"], 1)
            self.assertEqual((len(jobs), jobs.valid_listings, jobs.errors), (0, 0, 1))
            self.assertEqual(jobs.failure_counts, {f"http_{status}": 1})
            self.assertEqual(jobs.pagination_stops, {f"http_{status}": 1})
            self.assertEqual(get.call_count, 1)

    def test_rate_limit_on_detail_stops_requests_and_preserves_cards(self):
        rates: Counter[str] = Counter()
        with (
            patch.object(jm, "RATE_LIMIT_STATS", rates),
            patch.object(jm.time, "sleep") as sleep,
            patch.object(jm._PUBLIC_CLIENT, "_send", side_effect=[
                response(card(1) + card(2)), response(status=204), response(status=429),
            ]) as send,
        ):
            jobs = jm.fetch_linkedin("platform", "India")
        self.assertEqual((len(jobs), jobs.errors), (2, 1))
        self.assertEqual(jobs[0]["description"], "Platform Engineer Acme & Co Remote - India")
        self.assertEqual(rates, {"www.linkedin.com:429": 1})
        self.assertEqual(jobs.failure_counts, {"http_429": 1})
        self.assertEqual(send.call_count, 3)
        self.assertGreaterEqual(sleep.call_count, 2)
        # The guarded client adds its honest default UA below _send; no source override is supplied.
        for call in send.call_args_list:
            self.assertEqual(call.args[2], "www.linkedin.com")
            self.assertNotIn("User-Agent", call.args[4])
        self.assertTrue(USER_AGENT.startswith("ai-job-radar/"))

    def test_registry_keeps_one_job_task_and_limits_additional_profile_terms(self):
        terms = ["platform engineer", "sre", "devops", "support", "SRE", "cloud", "security", "python", "ops", "qa"]
        first = '"Platform Engineer" OR "SRE" OR "Devops" OR "Support"'
        with (
            patch.object(jm.cfg, "TITLE_KEYWORDS", terms),
            patch.object(jm.cfg, "LINKEDIN_BOOLEAN_QUERIES", [first]),
        ):
            tasks = [(fetch, args) for _, fetch, args in jm.iter_source_tasks({"target_region": "India"})
                     if fetch is jm.fetch_linkedin]
        self.assertEqual(tasks, [(jm.fetch_linkedin, ((first, '"cloud" OR "security" OR "python" OR "ops"'), "India"))])


if __name__ == "__main__":
    unittest.main()
