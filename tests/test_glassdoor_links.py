import re
import unittest
from pathlib import Path
from unittest.mock import patch

import job_monitor as monitor
from glassdoor_registry import VERIFIED_GLASSDOOR_URLS, resolve_glassdoor_url, safe_glassdoor_url
from i18n import JOB_ALERT_LABELS

ATLASSIAN = 'https://glassdoor.com/Overview/Working-at-Atlassian-EI_IE115699.11,20.htm'


class GlassdoorTests(unittest.TestCase):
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
