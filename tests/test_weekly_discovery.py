import json
import unittest
from unittest.mock import Mock, call, patch

from requests import Response

import weekly_audit as audit
from outbound_https import USER_AGENT


CAREERS = "https://company.example/careers"
ROBOTS = "https://company.example/robots.txt"


def response(status: int, text: str = "", *, location: str = "", content_type: str = "text/plain") -> Response:
    reply = Response()
    reply.status_code = status
    reply.headers["Content-Type"] = content_type
    if location:
        reply.headers["Location"] = location
    reply._content = text.encode()
    return reply


class WeeklyCareerDiscoveryTests(unittest.TestCase):
    def setUp(self):
        # Exercise the real guarded GET and redirect handling without DNS or connections.
        self.send = self.enterContext(patch.object(audit.mv._PUBLIC_CLIENT, "_send"))
        self.enterContext(patch.object(audit.mv.time, "sleep"))
        self.enterContext(patch.object(audit.mv, "_DOMAIN_LAST_CALL", {}))

    def test_explicit_crawler_rule_blocks_before_requesting_the_page(self):
        rules = "User-agent: ai-job-radar\nDisallow: /careers\n\nUser-agent: *\nDisallow:\n"
        self.send.side_effect = [response(200, rules)]
        self.assertEqual(audit.extract_jsonld_jobs("Example", CAREERS), [])
        self.assertEqual([c.args[1] for c in self.send.call_args_list], [ROBOTS])

    def test_list_type_and_href_only_links_survive_description_cleanup(self):
        page = json.dumps({"@graph": [None, {"@type": ["Organization"]}, {
            "@type": ["Thing", "JobPosting"],
            "title": "Support Engineer",
            "description": '<p>Apply at <a href="//jobs.lever.co/fixture-company/opening">our board</a>.</p>',
        }]})
        self.send.side_effect = [response(200, "User-agent: *\nDisallow: /private\n"),
                                 response(200, f'<script type="application/ld+json">{page}</script>')]
        jobs = audit.extract_jsonld_jobs("Example", "https://COMPANY.example:443/careers#jobs")
        self.assertEqual([c.args[1] for c in self.send.call_args_list], [ROBOTS, CAREERS])
        self.assertTrue(all(c.args[4]["User-Agent"] == USER_AGENT for c in self.send.call_args_list))
        self.assertEqual([job["description"] for job in jobs], ["Apply at our board ."])
        self.assertEqual(audit.discover_new_ats_boards(jobs), {"lever": ["fixture-company"]})

    def test_explicit_missing_rules_allow_the_page(self):
        for status in (404, 410):
            with self.subTest(status=status):
                self.send.reset_mock()
                self.send.side_effect = [response(status), response(200)]
                self.assertEqual(audit.extract_jsonld_jobs("Example", CAREERS), [])
                self.assertEqual([c.args[1] for c in self.send.call_args_list], [ROBOTS, CAREERS])

    def test_unavailable_rules_skip_the_page(self):
        for reply in (
            response(401), response(403), response(429), response(503),
            response(200, "<!doctype html><title>Unavailable</title>", content_type="text/html"),
        ):
            with self.subTest(status=reply.status_code):
                self.send.reset_mock()
                self.send.side_effect = [reply]
                self.assertEqual(audit.extract_jsonld_jobs("Example", CAREERS), [])
                self.assertEqual([c.args[1] for c in self.send.call_args_list], [ROBOTS])

    def test_transport_failure_on_robots_skips_the_page(self):
        self.send.side_effect = OSError("offline fixture")
        self.assertEqual(audit.extract_jsonld_jobs("Example", CAREERS), [])
        self.assertEqual([c.args[1] for c in self.send.call_args_list], [ROBOTS])

    def test_robots_and_career_redirects_are_not_followed(self):
        for location in ("/openings", "https://other.example/openings"):
            with self.subTest(location=location, request="robots"):
                self.send.reset_mock()
                self.send.side_effect = [response(302, location=location)]
                self.assertEqual(audit.extract_jsonld_jobs("Example", CAREERS), [])
                self.assertEqual([c.args[1] for c in self.send.call_args_list], [ROBOTS])
            with self.subTest(location=location, request="careers"):
                self.send.reset_mock()
                self.send.side_effect = [response(404), response(302, location=location)]
                self.assertEqual(audit.extract_jsonld_jobs("Example", CAREERS), [])
                self.assertEqual([c.args[1] for c in self.send.call_args_list], [ROBOTS, CAREERS])

    def test_unsupported_scheme_or_port_is_rejected_before_fetching_robots(self):
        for url in ("http://company.example/careers", "https://company.example:8443/careers"):
            with self.subTest(url=url):
                self.assertEqual(audit.extract_jsonld_jobs("Example", url), [])
        self.send.assert_not_called()

    def test_empty_rules_allow_valid_jsonld_alongside_malformed_entries(self):
        page = (
            '<script type="application/ld+json">{"@graph": "not a list"}</script>'
            '<script type="application/ld+json">{"incomplete":</script>'
            '<script type="application/ld+json">'
            '[null,{"@type":"JobPosting","title":17},{"@type":"JobPosting","title":"Support Engineer"}]'
            '</script>'
        )
        self.send.side_effect = [response(200), response(200, page)]
        jobs = audit.extract_jsonld_jobs("Example", CAREERS)
        self.assertEqual([job["title"] for job in jobs], ["Support Engineer"])


class WeeklyBoardDiscoveryTests(unittest.TestCase):
    def test_discovery_reads_href_in_raw_description_and_preserves_url_discovery(self):
        jobs = [{
            "url": "https://boards.greenhouse.io/discovery-fixture/jobs/1",
            "description": '<a href="https://jobs.ashbyhq.com/other-fixture/opening">Apply</a>',
        }]
        self.assertEqual(audit.discover_new_ats_boards(jobs), {
            "greenhouse": ["discovery-fixture"], "ashby": ["other-fixture"],
        })

    def test_verification_stops_at_three_relevant_boards_using_provider_policy(self):
        replies = [Mock(status_code=200, **{"json.return_value": {"jobs": [{"title": title}]}})
                   for title in ("Sales Manager", "Support Engineer", "Support Engineer", "Support Engineer")]
        with (
            patch.object(audit, "_known_ats_boards", return_value={"greenhouse": set()}),
            patch.object(audit.cfg, "TITLE_KEYWORDS", ["support engineer"]),
            patch.object(audit.cfg, "EXCLUDE_TITLE_KEYWORDS", []),
            patch.object(audit.mv, "safe_get", side_effect=replies) as get,
            patch.object(audit, "register_boards", return_value=[]) as register,
        ):
            audit.auto_register_verified_boards({"greenhouse": ["other", "one", "two", "three", "four"]})
        register.assert_called_once_with({"greenhouse": ["one", "two", "three"]})
        self.assertEqual(get.call_args_list, [
            call(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", timeout=10,
                 ats="greenhouse", allow_redirects=False)
            for slug in ("other", "one", "two", "three")
        ])
