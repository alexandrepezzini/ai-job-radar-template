import unittest
from datetime import UTC, datetime
from html import escape
from unittest.mock import call, patch

import requests

import job_monitor as jm


ORIGIN = "https://weworkremotely.com"


def response(body="", *, status=200):
    result = requests.Response()
    result.status_code = status
    result._content = body.encode("utf-8")
    return result


def feed(*items):
    return response('<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
                    + "".join(items) + "</channel></rss>")


def item(slug, *, title="Acme & Co: Platform Engineer", region=None, description=None, date=None, url=None):
    url = f"{ORIGIN}/remote-jobs/{slug}" if url is None else url
    fields = f"<title>{escape(title)}</title><link>{escape(url)}</link>"
    if region is not None:
        fields += f"<region>{escape(region)}</region>"
    if description is not None:
        fields += f"<description>{description}</description>"
    if date is not None:
        fields += f"<pubDate>{escape(date)}</pubDate>"
    return f"<item>{fields}</item>"


class WeWorkRemotelyTests(unittest.TestCase):
    def test_reads_documented_feeds_and_rss_fields_without_following_posting_links(self):
        cdata = "<![CDATA[<p>Required qualifications</p><p>Linux &amp; Python</p><script>hidden</script>]]>"
        escaped_html = escape("<p>Keep this description.</p><ul><li>Kubernetes</li></ul>")
        with patch.object(jm, "safe_get", side_effect=[
            feed(item("support", region="United States Only", description=cdata,
                      date="Tue, 08 Dec 2026 18:00:00 -0500")),
            feed(item("devops", region="Anywhere in the World", description=escaped_html)),
            feed(item("software", title="Software Engineer", region="",
                      description="Fully remote, but only in a specified region.")),
        ]) as get:
            jobs = jm.fetch_weworkremotely()
        self.assertIsInstance(jobs, jm.SourceJobs)
        self.assertEqual(jobs.errors, 0)
        self.assertEqual(get.call_args_list, [
            call(f"{ORIGIN}/categories/remote-{category}-jobs.rss",
                 ats="weworkremotely", same_origin=True, max_retries=1)
            for category in ("customer-support", "devops-sysadmin", "programming")
        ])
        self.assertEqual(jobs[0], {
            "source": "WeWorkRemotely",
            "company": "Acme & Co",
            "title": "Platform Engineer",
            "location": "United States Only",
            "url": f"{ORIGIN}/remote-jobs/support",
            "description": "Required qualifications\nLinux & Python",
            "published_dt": datetime(2026, 12, 8, 23, tzinfo=UTC),
        })
        self.assertEqual(jobs[1]["location"], "Anywhere in the World")
        self.assertEqual(jobs[1]["description"], "Keep this description.\nKubernetes")
        self.assertEqual(jobs[2]["company"], "WWR")
        self.assertEqual(jobs[2]["location"], "Remote - Unspecified")
        self.assertIsNone(jobs[2]["published_dt"])

    def test_caps_rows_per_feed_and_deduplicates_tracking_variants(self):
        tracked = f"{ORIGIN}/remote-jobs/shared/?utm_source=feed&other=1#detail"
        with patch.object(jm, "safe_get", side_effect=[
            feed(item("shared"), *(item(f"support-{i}") for i in range(25))),
            feed(item("shared", url=tracked, region="EMEA Only", description="Linux"),
                 *(item(f"devops-{i}") for i in range(25))),
            feed(item("shared", region="Anywhere in the World"), item("software")),
        ]):
            jobs = jm.fetch_weworkremotely()
        self.assertEqual((len(jobs), jobs.errors), (50, 0))
        self.assertEqual(jobs[0]["url"], f"{ORIGIN}/remote-jobs/shared")
        self.assertEqual(jobs[0]["location"], "EMEA Only")
        self.assertEqual(jobs[0]["description"], "Linux")
        self.assertEqual(jobs[-1]["url"], f"{ORIGIN}/remote-jobs/software")

    def test_counts_failed_feeds_and_malformed_items_but_retains_successes(self):
        with patch.object(jm, "safe_get", side_effect=[
            response(status=503),
            response("<rss><channel>"),
            feed(item("missing-title", title="Acme:"), item("missing-link", url=""),
                 item("offsite", url="https://weworkremotely.com.example.org/remote-jobs/offsite"),
                 item("bad-date", date="yesterday"), item("good")),
        ]):
            jobs = jm.fetch_weworkremotely()
        self.assertEqual(jobs.errors, 6)
        self.assertEqual([job["url"].rsplit("/", 1)[-1] for job in jobs], ["bad-date", "good"])
        self.assertIsNone(jobs[0]["published_dt"])

    def test_empty_rss_is_valid_but_unexpected_documents_and_dtd_are_errors(self):
        for invalid in (response("<html><body>Sign in</body></html>"), response("<rss/>"),
                        response('<!DOCTYPE rss SYSTEM "urn:invalid"><rss><channel/></rss>')):
            with (
                self.subTest(body=invalid.text),
                patch.object(jm, "safe_get", side_effect=[feed(), None, invalid]),
            ):
                jobs = jm.fetch_weworkremotely()
            self.assertEqual(jobs, [])
            self.assertEqual(jobs.errors, 2)


if __name__ == "__main__":
    unittest.main()
