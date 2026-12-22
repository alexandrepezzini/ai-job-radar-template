"""Offline security, rendering, and accessibility checks for the static jobs viewer."""

import os
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from playwright.sync_api import Page, Route

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = 'https://viewer-test.invalid'
API = 'https://api.github.com'
REPO = 'fixture-owner/private-radar'
REPO_PATH = f'/repos/{REPO}'
JOBS_PATH = f'{REPO_PATH}/contents/data/latest_matches.json'
AUDIT_PATH = f'{REPO_PATH}/contents/data/latest_audit.json'
TOKEN = '-'.join(('synthetic', 'read-only', 'fixture'))


class JobsViewerMarkupTests(unittest.TestCase):
    def test_only_local_assets_and_approved_api_connections(self) -> None:
        from bs4 import BeautifulSoup

        page = BeautifulSoup((ROOT / 'docs/jobs.html').read_text(encoding='utf-8'), 'html.parser')
        csp = page.select_one('meta[http-equiv="Content-Security-Policy"]')
        if csp is None:
            self.fail('Missing Content Security Policy')
        directives = (item.split() for item in str(csp["content"]).split(";"))
        connections = [parts[1:] for parts in directives if parts and parts[0].lower() == "connect-src"]
        self.assertEqual(len(connections), 1)
        self.assertEqual(connections[0], ["https://api.github.com", "https://api.web3forms.com"])
        self.assertEqual([tag.get('src') for tag in page.select('script')], ['jobs-viewer.mjs', 'nav-shell.mjs'])
        self.assertIsNotNone(page.select_one('#token[type=password][autocomplete=off]'))


@unittest.skipUnless(os.environ.get('RUN_A11Y') == '1', 'requires opt-in Chromium')
class JobsViewerBrowserTests(unittest.TestCase):
    def setUp(self) -> None:
        from playwright.sync_api import sync_playwright

        now = datetime.now(UTC)
        self.jobs = {
            'schema_version': 1,
            'generated_at': now.isoformat(),
            'matches': [self.job('New <em>job</em>', 'Example', 54, now - timedelta(days=1)),
                        self.job('Older job', 'Other', 98, now - timedelta(days=6))],
        }
        self.audit = {
            'schema_version': 1, 'generated_at': now.isoformat(),
            'source_health': [{'source': 'fixture', 'status': 'complete', 'detail_mode': 'description',
                               'fetched_count': 3, 'matched_count': 2}],
            'skill_candidates': [{'skill': 'SQL', 'title': 'Analyst', 'company': 'Example'}],
        }
        self.metadata: dict[str, object] = {'full_name': REPO, 'private': True}
        self.overrides: dict[str, tuple[int, object]] = {}
        self.gets: list[str] = []
        self.unexpected: list[str] = []
        self.page_errors: list[str] = []
        pw = self.enterContext(sync_playwright())
        browser = pw.chromium.launch(args=['--disable-background-networking', '--host-resolver-rules=MAP * ~NOTFOUND'])
        self.addCleanup(browser.close)
        context = browser.new_context(locale='en-US', viewport={'width': 375, 'height': 850}, service_workers='block')
        context.route('**/*', self.route)
        self.addCleanup(lambda: self.assertEqual(self.unexpected, []))
        self.addCleanup(lambda: self.assertEqual(self.page_errors, []))
        self.page: Page = context.new_page()
        self.page.set_default_timeout(4000)
        self.page.on('pageerror', lambda error: self.page_errors.append(str(error)))
        self.page.goto(f'{ORIGIN}/jobs.html')

    @staticmethod
    def job(title: str, company: str, fit: int | float, date: datetime) -> dict[str, object]:
        return {'id': company, 'title': title, 'company': company, 'location': 'Remote',
                'source': 'fixture', 'url': 'https://jobs.example.invalid/role', 'fit_percent': fit,
                'salary_info': None, 'matched_at': date.isoformat()}

    def route(self, route: 'Route') -> None:
        request = route.request
        url = urlsplit(request.url)
        origin = f'{url.scheme}://{url.netloc}'
        assets = {'/jobs.html': 'text/html', '/jobs-viewer.mjs': 'text/javascript', '/jobs.css': 'text/css',
                  '/favicon.svg': 'image/svg+xml', '/og-image.png': 'image/png',
                  '/session-keys.mjs': 'text/javascript', '/locale-pref.mjs': 'text/javascript',
                  '/demo-data.mjs': 'text/javascript',
                  '/status-banner.mjs': 'text/javascript', '/status-banner.css': 'text/css',
                  '/nav-shell.mjs': 'text/javascript', '/nav-shell.css': 'text/css'}
        if origin == ORIGIN and request.method == 'GET' and url.path in assets and not url.query:
            file = ROOT / 'docs' / url.path[1:]
            if file.is_file():
                route.fulfill(path=file, content_type=assets[url.path])
                return
        payloads = {REPO_PATH: self.metadata, JOBS_PATH: self.jobs, AUDIT_PATH: self.audit}
        if origin == API and url.path in payloads and not url.query:
            headers = {'access-control-allow-origin': ORIGIN, 'access-control-allow-headers': 'authorization, accept'}
            if request.method == 'OPTIONS':
                route.fulfill(status=204, headers=headers)
                return
            if request.method == 'GET' and request.headers.get('authorization') == f'Bearer {TOKEN}':
                self.gets.append(url.path)
                status, payload = self.overrides.get(url.path, (200, payloads[url.path]))
                route.fulfill(status=status, headers=headers, json=payload)
                return
        self.unexpected.append(f'{request.method} {origin}{url.path}')
        route.abort()

    def load(self, repo: str = REPO) -> None:
        self.page.locator('#repo').fill(repo)
        self.page.locator('#token').fill(TOKEN)
        self.page.locator('#load').click()

    def set_theme(self, theme: str) -> None:
        btn = self.page.locator('#theme')
        for _ in range(3):
            if btn.get_attribute('data-theme-value') == theme:
                return
            btn.click()
        self.assertEqual(btn.get_attribute('data-theme-value'), theme)

    def test_template_invalid_and_nonprivate_repos_are_blocked(self) -> None:
        from playwright.sync_api import expect

        self.load('https://github.com.evil.invalid/fixture-owner/private-radar')
        expect(self.page.locator('#session-status')).to_contain_text('valid GitHub repository')
        self.load('https://github.com/AlexandrePezzini/AI-Job-Radar-Template.git')
        expect(self.page.locator('#session-status')).to_contain_text('public template')
        self.assertEqual(self.gets, [])
        self.metadata['private'] = 'true'
        self.load()
        expect(self.page.locator('#session-status')).to_contain_text('private repository')
        self.assertEqual(self.gets, [REPO_PATH])

    def test_filter_sort_render_audit_and_clear(self) -> None:
        from playwright.sync_api import expect

        self.load(f'https://github.com/{REPO}.git')
        jobs = self.page.locator('#job-results li')
        expect(jobs).to_have_count(2)
        self.assertEqual(self.gets[0], REPO_PATH)
        self.assertCountEqual(self.gets[1:], [JOBS_PATH, AUDIT_PATH])
        expect(jobs.first).to_contain_text('New <em>job</em>')
        expect(jobs.first.locator('em')).to_have_count(0)
        expect(jobs.first).to_contain_text('Found:')
        self.page.locator('#sort').select_option('fit')
        expect(jobs.first).to_contain_text('Older job')
        self.page.locator('#age').select_option('3')
        expect(jobs).to_have_count(1)
        self.page.locator('#search').fill('other')
        expect(jobs).to_have_count(0)
        self.page.locator('#age').select_option('all')
        expect(jobs.first).to_contain_text('Older job')
        self.page.locator('#jobs-tab').focus()
        self.page.keyboard.press('ArrowRight')
        expect(self.page.locator('#audit-tab')).to_be_focused()
        expect(self.page.locator('#audit-results')).to_contain_text('SQL')
        expect(self.page.locator('#token')).to_have_value('')
        expect(self.page.locator('#token-session')).to_be_visible()
        self.assertEqual(self.page.evaluate('() => localStorage.length'), 0)
        self.assertEqual(
            self.page.evaluate("() => sessionStorage.getItem('ai-job-radar:session-key:github')"),
            TOKEN,
        )
        self.page.locator('#clear').click()
        expect(jobs).to_have_count(0)
        expect(self.page.locator('#audit-results')).to_be_empty()
        expect(self.page.locator('#source option')).to_have_count(1)
        expect(self.page.locator('#search')).to_have_value('')
        expect(self.page.locator('#token-session')).to_be_hidden()
        self.assertEqual(self.page.evaluate('() => [localStorage.length, sessionStorage.length]'), [0, 0])
        self.page.locator('#load').click()
        expect(self.page.locator('#session-status')).to_contain_text('token')
        self.assertEqual(len(self.gets), 3)

    def test_staffing_context_preserves_apply(self) -> None:
        self.jobs['matches'] = [self.job('Engineer', 'Crossover, Inc.', 80, datetime.now(UTC))]
        self.load()
        for locale, phrase in [('en-US', 'may be undisclosed'), ('pt-BR', 'empregador final'),
                               ('es-MX', 'empleador final')]:
            self.page.select_option('#language', locale)
            self.page.get_by_text(phrase).wait_for()
            self.assertEqual(self.page.locator('.card-actions a').first.get_attribute('href'),
                             'https://jobs.example.invalid/role')

    def test_reviews_require_verified_identity_and_safe_url(self) -> None:
        from playwright.sync_api import expect

        now = datetime.now(UTC)
        verified = 'https://glassdoor.com/Overview/Working-at-Atlassian-EI_IE115699.11,20.htm'
        self.jobs['matches'] = [
            {**self.job('Verified role', 'Atlassian Inc.', 80, now), 'glassdoor_url': verified},
            {**self.job('Unverified role', 'Atlassian Consulting', 80, now), 'glassdoor_url': verified},
            {**self.job('Unsafe role', 'Atlassian', 80, now), 'glassdoor_url': verified + '?next=elsewhere'},
        ]
        self.load()
        for locale, label in (('en-US', 'Learn more about the company'), ('pt-BR', 'Saiba mais sobre a empresa'),
                              ('es-MX', 'Conoce más sobre la empresa')):
            self.page.locator('#language').select_option(locale)
            links = self.page.locator('#job-results a[href*="glassdoor"]')
            expect(links).to_have_count(1)
            expect(links).to_contain_text(label)
            expect(links).to_have_attribute('rel', 'noopener noreferrer')
            expect(links).to_have_attribute('target', '_blank')

    def test_card_actions_use_discovered_reviews_and_localized_apply(self) -> None:
        from playwright.sync_api import expect

        now = datetime.now(UTC)
        review = 'https://glassdoor.com/Overview/Working-at-BeyondTrust-EI_IE1234.11,22.htm'
        self.jobs['matches'] = [
            {**self.job('Role', 'BeyondTrust', 80, now), 'glassdoor_url': review},
            {**self.job('Other role', 'BeyondTrust Consulting', 80, now), 'glassdoor_url': review},
            self.job('Agency role', 'Crossover, Inc.', 80, now),
        ]
        self.load()
        self.page.evaluate((ROOT / 'tests/vendor/axe-4.11.1.min.js').read_text())
        for locale, label, sim_label, search_label in (
            ('en-US', 'Apply / View job', 'Simulate interview', 'Learn more about the company (search)'),
            ('pt-BR', 'Candidatar-se / Ver vaga', 'Simular entrevista', 'Saiba mais sobre a empresa (pesquisa)'),
            ('es-MX', 'Postularse / Ver vacante', 'Simular entrevista', 'Conoce más sobre la empresa (búsqueda)'),
        ):
            self.page.locator('#language').select_option(locale)
            for theme in ('light', 'dark'):
                with self.subTest(locale=locale, theme=theme):
                    self.set_theme(theme)
                    actions = self.page.locator('.card-actions')
                    expect(actions).to_have_count(3)
                    expect(actions.nth(0).locator(':scope > *')).to_have_count(4)
                    expect(actions.nth(1).locator(':scope > *')).to_have_count(4)
                    expect(actions.nth(2).locator(':scope > *')).to_have_count(3)
                    apply = actions.nth(0).get_by_role('link', name=label)
                    expect(actions.nth(0).get_by_role('button', name=sim_label)).to_be_visible()
                    expect(apply).to_have_attribute('href', 'https://jobs.example.invalid/role')
                    expect(apply).to_have_attribute('target', '_blank')
                    expect(apply).to_have_attribute('rel', 'noopener noreferrer')
                    # Card 2 rejected spoofed Glassdoor URL and fell back to safe Google company search.
                    fallback = actions.nth(1).get_by_role('link', name=search_label)
                    expect(fallback).to_be_visible()
                    fallback_href = fallback.get_attribute('href') or ''
                    self.assertTrue(fallback_href.startswith('https://www.google.com/search?q='))
                    self.assertIn('BeyondTrust+Consulting', fallback_href)
                    expect(fallback).to_have_attribute('target', '_blank')
                    expect(fallback).to_have_attribute('rel', 'noopener noreferrer')
                    expect(actions.nth(1).locator('a[href*="glassdoor.com"]')).to_have_count(0)
                    # Card 3 (undisclosed staffing) omits both Glassdoor and company search links.
                    expect(actions.nth(2).locator('a[href*="google.com/search"]')).to_have_count(0)
                    expect(actions.nth(2).locator('a[href*="glassdoor"]')).to_have_count(0)
                    self.assertEqual(actions.nth(0).evaluate("node => getComputedStyle(node).gap"), '8px')
                    for idx in (0, 1, 2):
                        for control in actions.nth(idx).locator(':scope > *').all():
                            self.assertTrue(
                                control.evaluate("node => Math.min(node.offsetWidth, node.offsetHeight) >= 24")
                            )
                    self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
                    self.assertEqual(actions.nth(1).evaluate("""async node => (await axe.run(node)).violations
                        .map(item => item.id)"""), [])

    def test_handoff_prefills_repository_without_loading_or_retaining_token(self) -> None:
        from playwright.sync_api import expect

        self.page.evaluate('(repo) => sessionStorage.setItem("ai_job_radar_handoff", JSON.stringify({repo}))', REPO)
        self.page.reload()
        expect(self.page.locator('#repo')).to_have_value(REPO)
        expect(self.page.locator('#token')).to_have_value('')
        self.assertIsNone(self.page.evaluate('sessionStorage.getItem("ai_job_radar_handoff")'))
        self.assertEqual(self.gets, [])

    def test_handoff_token_is_consumed_once_and_persists_until_cleared(self) -> None:
        from playwright.sync_api import expect

        self.page.evaluate("""([repo, token]) => sessionStorage.setItem(
            'ai_job_radar_handoff', JSON.stringify({repo, token}))""", [REPO, TOKEN])
        self.page.reload()
        expect(self.page.locator('#repo')).to_have_value(REPO)
        expect(self.page.locator('#token')).to_have_value(TOKEN)
        self.assertIsNone(self.page.evaluate("sessionStorage.getItem('ai_job_radar_handoff')"))
        self.assertEqual(self.gets, [])
        self.page.locator('#load').click()
        expect(self.page.locator('#jobs-status')).to_contain_text('2 of 2 jobs')
        expect(self.page.locator('#token')).to_have_value('')
        expect(self.page.locator('#token-session')).to_be_visible()
        self.assertEqual(self.gets[0], REPO_PATH)
        # Reloading in the same tab keeps the token in sessionStorage so clicking Load reuses it.
        self.page.reload()
        expect(self.page.locator('#repo')).to_have_value(REPO)
        expect(self.page.locator('#token')).to_have_value('')
        expect(self.page.locator('#token-session')).to_be_visible()
        self.page.locator('#load').click()
        expect(self.page.locator('#jobs-status')).to_contain_text('2 of 2 jobs')
        self.page.locator('#clear-token').click()
        expect(self.page.locator('#token-session')).to_be_hidden()
        self.assertIsNone(self.page.evaluate("sessionStorage.getItem('ai-job-radar:session-key:github')"))

    def test_handoff_token_is_cleared_on_exit_or_repository_change(self) -> None:
        from playwright.sync_api import expect

        for action in ('pagehide', 'change-repo'):
            with self.subTest(action=action):
                self.page.evaluate("""([repo, token]) => sessionStorage.setItem(
                    'ai_job_radar_handoff', JSON.stringify({repo, token}))""", [REPO, TOKEN])
                self.page.reload()
                expect(self.page.locator('#token')).to_have_value(TOKEN)
                if action == 'pagehide':
                    self.page.evaluate("window.dispatchEvent(new Event('pagehide'))")
                else:
                    self.page.locator('#repo').fill('other/private-repo')
                    self.assertIsNone(self.page.evaluate("sessionStorage.getItem('ai-job-radar:session-key:github')"))
                expect(self.page.locator('#token')).to_have_value('')
        self.assertEqual(self.gets, [])

    def test_invalid_handoff_token_is_discarded(self) -> None:
        from playwright.sync_api import expect

        for malformed in ('invalid token', 'a' * 513, 42):
            with self.subTest(malformed=malformed):
                self.page.evaluate("""([repo, token]) => sessionStorage.setItem(
                    'ai_job_radar_handoff', JSON.stringify({repo, token}))""", [REPO, malformed])
                self.page.reload()
                expect(self.page.locator('#repo')).to_have_value(REPO)
                expect(self.page.locator('#token')).to_have_value('')
                self.assertIsNone(self.page.evaluate("sessionStorage.getItem('ai_job_radar_handoff')"))
        self.assertEqual(self.gets, [])

    def test_unsafe_job_url_and_missing_audit_have_separate_messages(self) -> None:
        from playwright.sync_api import expect

        item = self.job('Unsafe job', 'Example', 70, datetime.now(UTC))
        self.jobs['matches'] = [dict(item, url='javascript:alert(1)')]
        self.overrides[AUDIT_PATH] = (404, {})
        self.load()
        expect(self.page.locator('#jobs-status')).to_contain_text('unsupported or invalid')
        expect(self.page.locator('#job-results a')).to_have_count(0)
        self.page.locator('#audit-tab').click()
        expect(self.page.locator('#audit-status')).to_contain_text('Sunday at 11:30 UTC')

    def test_missing_matches_explains_how_to_generate_snapshot(self) -> None:
        from playwright.sync_api import expect

        self.overrides[JOBS_PATH] = (404, {})
        self.load()
        expect(self.page.locator('#session-status')).to_have_attribute('data-tone', 'warning')
        expect(self.page.locator('#session-status').get_by_role('status')).to_contain_text('could not be loaded')
        expect(self.page.locator('#jobs-status')).to_have_attribute('data-tone', 'warning')
        expect(self.page.locator('#primary-navigation a[href="setup.html"]')).to_have_text('Setup Guide')
        expect(self.page.locator('#token')).to_have_value('')
        for locale, branch in (('en-US', 'default branch'), ('pt-BR', 'branch padrão'),
                               ('es-MX', 'rama predeterminada')):
            self.page.locator('#language').select_option(locale)
            status = self.page.locator('#jobs-status')
            expect(status).to_contain_text('Job Monitor')
            expect(status).to_contain_text(branch)

    def test_snapshot_bounds_timestamp_and_missing_repository(self) -> None:
        from playwright.sync_api import expect

        self.overrides[REPO_PATH] = (404, {})
        self.load()
        expect(self.page.locator('#session-status')).to_contain_text('not found or inaccessible')
        self.assertEqual(self.gets, [REPO_PATH])
        del self.overrides[REPO_PATH]
        for malformed in (
            dict(self.jobs, schema_version=2),
            dict(self.jobs, generated_at='2026-02-31T12:00:00Z'),
            dict(self.jobs, ignored='x' * 1_048_577),
        ):
            self.overrides[JOBS_PATH] = (200, malformed)
            self.load()
            expect(self.page.locator('#jobs-status')).to_contain_text('unsupported or invalid')
            expect(self.page.locator('#job-results')).to_be_empty()
        self.page.locator('#audit-tab').click()
        expect(self.page.locator('#audit-results')).to_contain_text('SQL')

    def test_producer_empty_optional_fields_and_localized_health(self) -> None:
        from playwright.sync_api import expect

        item = self.job('No location', 'Example', 70, datetime.now(UTC))
        self.jobs['matches'] = [dict(item, location='', salary_info='')]
        self.audit['source_health'] = [{'source': 'fixture', 'status': 'partial', 'detail_mode': 'title_location_only',
                                       'fetched_count': 3, 'matched_count': 2}]
        self.load()
        expect(self.page.locator('#job-results li')).to_have_count(1)
        expect(self.page.locator('#location option')).to_have_count(1)
        expect(self.page.locator('#job-results li')).not_to_contain_text('Salary:')
        self.page.locator('#language').select_option('es-MX')
        self.page.locator('#audit-tab').click()
        expect(self.page.locator('#audit-status')).to_have_attribute('data-tone', 'warning')
        expect(self.page.locator('#audit-status').get_by_role('status')).to_contain_text('resultados parciales')
        expect(self.page.locator('#audit-results')).to_contain_text('Nivel de detalle')
        expect(self.page.locator('#audit-results')).to_contain_text('Solo título y ubicación')

    def test_clear_repo_edits_and_exit_abort_pending_and_purge(self) -> None:
        from playwright.sync_api import expect

        self.page.evaluate("""() => {
          window.pending = [];
          window.releases = [];
          const original = window.fetch;
          window.fetch = (...args) => {
            if (!args[0].includes('/contents/')) return original(...args);
            window.pending.push(args[1].signal);
            return new Promise(resolve => window.releases.push(() => resolve(new Response('{}'))));
          };
        }""")
        for action in ('clear', 'repo', 'pagehide', 'beforeunload'):
            with self.subTest(action=action):
                self.page.evaluate('() => { window.pending = []; window.releases = []; }')
                self.load()
                self.page.wait_for_function('() => window.pending.length === 2')
                expect(self.page.locator('#jobs-data')).to_have_attribute('aria-busy', 'true')
                if action == 'clear':
                    self.page.locator('#clear').click()
                elif action == 'repo':
                    self.page.locator('#repo').fill('other/new-repo')
                else:
                    self.page.evaluate('event => window.dispatchEvent(new Event(event))', action)
                self.assertTrue(self.page.evaluate('window.pending.every(signal => signal.aborted)'))
                self.page.evaluate('window.releases.forEach(release => release())')
                expect(self.page.locator('#jobs-data')).to_have_attribute('aria-busy', 'false')
                expect(self.page.locator('#job-results')).to_be_empty()
                expect(self.page.locator('#audit-results')).to_be_empty()
                expect(self.page.locator('#token')).to_have_value('')

    def test_rejects_invalid_scan_diagnostics(self) -> None:
        from playwright.sync_api import expect

        self.jobs['diagnostics'] = {
            'funnel': dict(fetched=2**53, unique=0, passed_age=0, passed_mandatory=0, met_threshold=0),
            'top_rejections': [], 'top_demanded_skills': [], 'top_skill_gaps': [],
        }
        self.load()
        expect(self.page.locator('#jobs-status')).to_contain_text('unsupported or invalid')

    def test_375px_axe_all_languages_themes_and_tabs(self) -> None:
        from playwright.sync_api import expect

        self.jobs['diagnostics'] = {
            'funnel': dict(fetched=5, unique=4, passed_age=3, passed_mandatory=2, met_threshold=1),
            'top_rejections': [{'label': 'blocked_location', 'count': 1}],
            'top_demanded_skills': [{'label': 'python', 'count': 2}, {'label': 'w' * 80, 'count': 1}],
            'top_skill_gaps': [{'label': 'sql', 'count': 1}],
        }
        self.load()
        expect(self.page.locator('#job-results li')).to_have_count(2)
        self.page.evaluate((ROOT / 'tests/vendor/axe-4.11.1.min.js').read_text(encoding='utf-8'))
        headings = {
            'en-US': 'Scan diagnostics & skill gaps',
            'pt-BR': 'Diagnóstico da busca e lacunas de habilidades',
            'es-MX': 'Diagnóstico de búsqueda y brechas de habilidades',
        }
        for locale, heading in headings.items():
            self.page.locator('#language').select_option(locale)
            expect(self.page.locator('html')).to_have_attribute('lang', locale)
            for theme in ('light', 'dark', 'auto'):
                self.set_theme(theme)
                for tab in ('#jobs-tab', '#audit-tab'):
                    with self.subTest(locale=locale, theme=theme, tab=tab):
                        self.page.locator(tab).click()
                        if tab == '#jobs-tab':
                            card = self.page.locator('#scan-diagnostics')
                            expect(card.locator('summary')).to_have_text(heading)
                            expect(card).not_to_have_attribute('open', '')
                            summary = card.locator('summary')
                            target = summary.bounding_box()
                            if target is None:
                                self.fail('The diagnostics disclosure is not visible')
                            self.assertGreaterEqual(min(target['width'], target['height']), 24)
                            summary.focus()
                            expect(summary).to_be_focused()
                            summary.press('Enter')
                            expect(card).to_have_attribute('open', '')
                            expect(card).to_contain_text('python')
                            expect(card).to_contain_text('sql')
                        self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
                        violations = self.page.evaluate("""async () => (await axe.run({runOnly: {type: 'tag',
                            values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']}}))
                            .violations.map(item => item.id)""")
                        self.assertEqual(violations, [])
                        if tab == '#jobs-tab':
                            card.locator('summary').click()
        self.jobs['matches'] = []
        self.overrides[AUDIT_PATH] = (404, {})
        self.load()
        for locale, day in zip(headings, ('Sunday', 'domingo', 'domingo'), strict=True):
            self.page.locator('#language').select_option(locale)
            self.page.locator('#jobs-tab').click()
            expect(self.page.locator('#scan-diagnostics')).to_have_attribute('open', '')
            self.page.locator('#audit-tab').click()
            expect(self.page.locator('#audit-status')).to_contain_text(day)
            expect(self.page.locator('#audit-status')).to_contain_text('11:30 UTC')

    def test_job_card_matches_preview_layout_and_csp_meter(self) -> None:
        from playwright.sync_api import expect

        now = datetime.now(UTC)
        self.jobs['matches'] = [
            {
                **self.job('Senior Full-Stack Engineer', 'Northstar Cloud', 88, now),
                'location': 'Remote — Americas / Global',
                'source': 'Greenhouse',
                'salary_info': '$140,000 – $165,000 USD',
                'description_excerpt': 'TypeScript, React, Node.js, PostgreSQL, AWS',
                'connection_count': 2,
                'connection_names': ['Sample A', 'Sample B'],
            },
        ]
        self.load()
        card = self.page.locator('#job-results > li.job-card').first
        expect(card).to_be_visible()
        expect(card.locator('.job-card-top .job-kicker')).to_contain_text('Greenhouse')
        expect(card.locator('.job-card-top .job-kicker')).to_contain_text('Listed company')
        expect(card.locator('.job-card-top .job-score')).to_contain_text('88%')
        expect(card.locator('h2.job-title a')).to_have_text('Senior Full-Stack Engineer')
        expect(card.locator('.job-meta')).to_contain_text('Northstar Cloud')
        expect(card.locator('.job-meta')).to_contain_text('Remote — Americas / Global')
        expect(card.locator('.job-meta')).to_contain_text('Found:')
        tags = card.locator('.job-tags span')
        expect(tags).to_have_count(7)  # 5 skills + salary + referrals
        expect(card.locator('.job-tags')).to_contain_text('TypeScript')
        expect(card.locator('.job-tags')).to_contain_text('AWS')
        expect(card.locator('.job-tags .job-tag-salary')).to_contain_text('$140,000')
        expect(card.locator('.job-tags .job-tag-referral')).to_contain_text('Sample A')
        meter = card.locator('progress.job-meter')
        expect(meter).to_have_attribute('max', '100')
        expect(meter).to_have_attribute('value', '88')
        expect(meter).to_have_attribute('aria-hidden', 'true')
        # Strict Pack A CSP: zero inline style attributes anywhere inside the rendered card
        self.assertEqual(card.locator('[style]').count(), 0)
        # Verify contrast & zero overflow in both Light & Dark themes
        self.page.evaluate((ROOT / 'tests/vendor/axe-4.11.1.min.js').read_text(encoding='utf-8'))
        for theme in ('light', 'dark'):
            self.set_theme(theme)
            self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
            violations = self.page.evaluate("""async () => (await axe.run('#job-results', {runOnly: {type: 'tag',
                values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']}})).violations.map(i => i.id)""")
            self.assertEqual(violations, [])

    def test_matched_and_missing_skills_and_unified_card_buttons(self) -> None:
        from playwright.sync_api import expect

        now = datetime.now(UTC)
        self.jobs['matches'] = [
            {
                **self.job('Senior Engineer, Security Engineering', 'Techunting', 63.9, now),
                'location': 'Remote - Latin America',
                'source': 'LinkedIn',
                'description_excerpt': '',
                'matched_skills': ['SIEM', 'SOC', 'Incident Response'],
                'missing_skills': ['Terraform', 'Kubernetes'],
            },
        ]
        self.load()
        card = self.page.locator('#job-results > li.job-card').first
        expect(card.locator('.job-tags .job-tag-matched')).to_have_count(3)
        expect(card.locator('.job-tags .job-tag-missing')).to_have_count(2)
        expect(card.locator('.job-tags .job-tag-matched').first).to_contain_text('SIEM')
        expect(card.locator('.job-tags .job-tag-missing').first).to_contain_text('Terraform')

        # Verify localized aria-label cues for matched & missing chips (WCAG 1.4.1 non-color cue)
        for locale, matched_lbl, missing_lbl in (
            ('en-US', 'Matched skill: SIEM', 'Missing skill: Terraform'),
            ('pt-BR', 'Habilidade compatível: SIEM', 'Habilidade faltante: Terraform'),
            ('es-MX', 'Habilidad compatible: SIEM', 'Habilidad faltante: Terraform'),
        ):
            self.page.locator('#language').select_option(locale)
            expect(card.locator('.job-tags .job-tag-matched').first).to_have_attribute('aria-label', matched_lbl)
            expect(card.locator('.job-tags .job-tag-missing').first).to_have_attribute('aria-label', missing_lbl)

        # Verify all 4 action controls have unified non-underlined button styling and identical secondary chrome
        self.page.evaluate((ROOT / 'tests/vendor/axe-4.11.1.min.js').read_text(encoding='utf-8'))
        for theme in ('light', 'dark'):
            self.set_theme(theme)
            styles = card.locator('.card-actions > *').evaluate_all("""nodes => nodes.map(node => {
                const cs = getComputedStyle(node);
                return {
                    tag: node.tagName,
                    deco: cs.textDecorationLine,
                    color: cs.color,
                    bg: cs.backgroundColor,
                    border: cs.borderColor,
                    weight: cs.fontWeight,
                };
            })""")
            self.assertEqual(len(styles), 4)
            for item in styles:
                self.assertEqual(item['deco'], 'none', f'Unexpected underline on {item}')
            # Secondary controls (Tailor button, Simulate button, Company link) must share identical button chrome
            for sec in styles[2:]:
                self.assertEqual(sec['color'], styles[1]['color'])
                self.assertEqual(sec['bg'], styles[1]['bg'])
                self.assertEqual(sec['border'], styles[1]['border'])
                self.assertEqual(sec['weight'], styles[1]['weight'])
            # Missing skills chip must be visually distinct from matched skill chip
            chip_colors = card.evaluate("""node => {
                const m = getComputedStyle(node.querySelector('.job-tag-matched'));
                const g = getComputedStyle(node.querySelector('.job-tag-missing'));
                return [m.backgroundColor, g.backgroundColor, m.color, g.color];
            }""")
            self.assertNotEqual(chip_colors[0], chip_colors[1])
            self.assertNotEqual(chip_colors[2], chip_colors[3])
            violations = self.page.evaluate("""async () => (await axe.run('#job-results', {runOnly: {type: 'tag',
                values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']}})).violations.map(i => i.id)""")
            self.assertEqual(violations, [])
