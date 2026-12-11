import json
import re
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, patch

import job_monitor as monitor
from glassdoor_registry import VERIFIED_GLASSDOOR_URLS, resolve_glassdoor_url, safe_glassdoor_url
from i18n import JOB_ALERT_LABELS

ATLASSIAN = 'https://glassdoor.com/Overview/Working-at-Atlassian-EI_IE115699.11,20.htm'


class GlassdoorTests(unittest.TestCase):
    def test_exact_discovered_company_and_canonical_suffix(self) -> None:
        from glassdoor_registry import is_exact_company_glassdoor_url

        url = 'https://glassdoor.com/Overview/Working-at-BeyondTrust-EI_IE1234.11,22.htm'
        self.assertTrue(is_exact_company_glassdoor_url("BeyondTrust", url))
        self.assertFalse(is_exact_company_glassdoor_url("BeyondTrust Security Consulting", url))
        self.assertFalse(is_exact_company_glassdoor_url("BeyondTrust", url.replace(".11,22", "")))
        self.assertFalse(is_exact_company_glassdoor_url("BeyondTrust", "https://glassdoor.com/Search/"))

    def test_registry_atomic_and_bounded(self) -> None:
        from glassdoor_registry import record_verified_glassdoor_urls

        long_name = "A" * 390
        entries = {
            f"Company {long_name} {n}": f"https://glassdoor.com/Overview/Working-at-Company-{long_name}-{n}"
            "-EI_IE123.11,20.htm"
            for n in range(501)
        }
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'state' / 'glassdoor_registry.json'
            with patch("glassdoor_registry.os.replace", side_effect=OSError("fixture failure")):
                with self.assertRaises(OSError):
                    record_verified_glassdoor_urls(entries, path)
            self.assertFalse(path.exists())
            self.assertEqual(list(path.parent.iterdir()), [])
            self.assertEqual(record_verified_glassdoor_urls(entries, path), 500)
            self.assertEqual(len(json.loads(path.read_text())), 500)
            self.assertEqual(record_verified_glassdoor_urls(entries, path), 0)

    def test_weekly_search_budget_and_corroborating_domain(self) -> None:
        from weekly_audit import discover_glassdoor_urls

        domains = {f'Company {n}': {f'company{n}.example.com'} for n in range(12)}
        url = 'https://glassdoor.com/Overview/Working-at-Company-0-EI_IE123.11,20.htm'
        other = url.replace('IE123.', 'IE124.')
        def result(details: str, extra: str = "") -> Mock:
            return Mock(status_code=200, text=f"<rss><item><link>{url}</link><description>{details}"
                        f"</description></item>{extra}</rss>")

        good = result("Website: https://www.company0.example.com/")
        with patch("weekly_audit._GLASSDOOR_SEARCH.get", return_value=good) as get:
            self.assertEqual(discover_glassdoor_urls(domains), {"Company 0": url})
            self.assertEqual(get.call_count, 10)
            self.assertTrue(all(not call.kwargs["allow_redirects"] for call in get.call_args_list))
        homonym = f"<item><link>{other}</link><description>Website: other.example.com</description></item>"
        for response in (result("Mentions company0.example.com"), result("Website: company0.example.com.evil"),
                         result("Website: company0.example.com@other.example.com"),
                         result("Website: company0.example.com", homonym)):
            with patch("weekly_audit._GLASSDOOR_SEARCH.get", return_value=response):
                self.assertEqual(discover_glassdoor_urls({"Company 0": domains["Company 0"]}), {})

    def test_only_monitored_jobs_supply_employer_domains(self) -> None:
        from weekly_audit import _update_glassdoor_registry

        jobs = [{"company": "Fixture", "source": "Greenhouse", "posting_board": "fixture",
                 "url": "https://jobs.fixture.example/jobs/1"},
                {"company": "Unknown", "source": "Other", "url": "https://unknown.example/jobs/1"}]
        with (
            patch("weekly_audit._known_ats_boards", return_value={"greenhouse": {"fixture"}}),
            patch("weekly_audit.load_career_pages", return_value=[]),
            patch("weekly_audit.cfg.DIRECT_CAREER_URLS", []),
            patch("weekly_audit.read_snapshot", return_value={"matches": [{"company": "Unknown"}]}),
            patch("weekly_audit.discover_glassdoor_urls", return_value={}) as discover,
            patch("weekly_audit.record_verified_glassdoor_urls", return_value=0),
        ):
            _update_glassdoor_registry(jobs, datetime(2026, 12, 11, tzinfo=UTC))
        discover.assert_called_once_with({"fixture": {"fixture.example"}})

    def test_existing_snapshot_can_gain_review_url_without_validating_a_forgery(self) -> None:
        from glassdoor_registry import record_verified_glassdoor_urls
        from matches_export import read_snapshot, write_matches

        now = datetime(2026, 12, 11, tzinfo=UTC)
        posting = {"id": "a" * 64, "title": "Engineer", "company": "Fixture", "location": "Remote",
                   "source": "fixture", "url": "https://fixture.example.com/jobs/1", "fit_percent": 80}
        review = "https://glassdoor.com/Overview/Working-at-Fixture-EI_IE123.11,20.htm"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "latest_matches.json"
            write_matches(path, [posting], now=now)
            registry = Path(folder) / "glassdoor_registry.json"
            with patch("glassdoor_registry.STATE_PATH", registry):
                self.assertEqual(record_verified_glassdoor_urls({"Fixture": review}, registry), 1)
                self.assertEqual(read_snapshot(path, "matches")["matches"][0]["glassdoor_url"], review)
                write_matches(path, [], now=now)
                raw = json.loads(path.read_text())
                raw["matches"][0]["glassdoor_url"] = review.replace("IE123.", "IE999.")
                path.write_text(json.dumps(raw))
                with self.assertRaisesRegex(ValueError, "Invalid match row"):
                    read_snapshot(path, "matches")

    def test_only_exact_verified_company_names(self) -> None:
        self.assertEqual(resolve_glassdoor_url(' Atlassian, Inc. '), ATLASSIAN)
        for company in ('Atlassian Consulting', 'Atlassians', 'Unknown Corp.', 'Nubank'):
            self.assertIsNone(resolve_glassdoor_url(company))

    def test_browser_employer_ids_match_verified_registry(self) -> None:
        viewer = (Path(__file__).resolve().parents[1] / 'docs/jobs-viewer.mjs').read_text(encoding='utf-8')
        table = viewer.split('const glassdoorEmployers = new Map(Object.entries({', 1)[1].split('}));', 1)[0]
        entries = re.findall(r"(?:'([a-z ]+)'|([a-z]+)): '([0-9]+)'", table)
        self.assertEqual({name or simple: key for name, simple, key in entries}, {
            name: url.split('-EI_IE', 1)[1].split('.', 1)[0] for name, url in VERIFIED_GLASSDOOR_URLS.items()
        })

    def test_strict_canonical_overview_urls(self) -> None:
        self.assertEqual(safe_glassdoor_url(ATLASSIAN), ATLASSIAN)
        for value in (None, 'javascript:alert(1)', ATLASSIAN.replace('https:', 'http:'),
                      ATLASSIAN.replace('.com/', '.com.evil.test/'), ATLASSIAN + '?ref=test', ATLASSIAN + '#ref',
                      ATLASSIAN.replace('.com/', '.com:444/'), ATLASSIAN.replace('glassdoor.com', 'user@glassdoor.com'),
                      'https://glassdoor.com/Search/', 'https://glassdoor.com//example.test'):
            with self.subTest(value=value):
                self.assertIsNone(safe_glassdoor_url(value))

    def test_alerts_include_localized_link_only_for_verified_company(self) -> None:
        fit = {'top_ats': [], 'missing': [], 'fit_percent': 80}
        for locale, labels in JOB_ALERT_LABELS.items():
            for company in ('Atlassian', 'Atlassian Consulting'):
                job = {'company': company, 'title': 'Support Engineer', 'location': 'Remote',
                       'source': 'Fixture', 'url': 'https://example.test/jobs/1'}
                with patch.object(monitor, '_telegram_post', return_value=True) as deliver:
                    self.assertTrue(monitor.send_telegram('fixture', '1', job, fit, 'Unknown', 0, locale=locale))
                    message = deliver.call_args.args[2]
                item = (80, 'fixture-id', company, job['title'], job, fit, 'Unknown', '')
                digest = monitor._job_digest_line(item, locale=locale)
                for output in (message, digest):
                    self.assertEqual(ATLASSIAN in output, company == 'Atlassian')
                    self.assertEqual(labels['glassdoor'] in output, company == 'Atlassian')
