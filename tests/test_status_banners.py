"""Semantic banner contracts for the three GitHub Pages entry points."""

import os
import unittest
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

if TYPE_CHECKING:
    from playwright.sync_api import Route

DOCS = Path(__file__).resolve().parents[1] / 'docs'
BANNERS = {
    'index.html': {'status', 'repo-preview', 'input-error'},
    'jobs.html': {'session-status', 'jobs-status', 'audit-status'},
    'profile.html': {'status', 'publication-status', 'gemini-status', 'gemini-action-status',
                     'gemini-session-status', 'token-copy-status', 'parsed-repository',
                     'verified-destination', 'session-token-status', 'scan-progress'},
}


class StatusBannerMarkupTests(unittest.TestCase):
    def test_pages_use_shared_styles_and_semantic_markup(self) -> None:
        for path, ids in BANNERS.items():
            with self.subTest(page=path):
                page = BeautifulSoup((DOCS / path).read_text(encoding='utf-8'), 'html.parser')
                self.assertIsNotNone(page.select_one('link[rel=stylesheet][href="status-banner.css"]'))
                for banner_id in ids:
                    with self.subTest(banner=banner_id):
                        banner = page.select_one(f'#{banner_id}.status-banner')
                        if banner is None:
                            self.fail(f'Missing banner {banner_id}')
                        self.assertIsNotNone(banner.select_one('svg[aria-hidden=true][focusable=false] path'))
                        self.assertIsNotNone(banner.select_one('[role=status]'))
                        self.assertIsNotNone(banner.select_one('[role=alert]'))
                        self.assertNotIn('hidden', banner.attrs)


@unittest.skipUnless(os.environ.get('RUN_A11Y') == '1', 'requires opt-in Chromium')
class StatusBannerBrowserTests(unittest.TestCase):
    def test_landing_validation_is_localized_and_clears(self) -> None:
        from playwright.sync_api import expect, sync_playwright

        origin = 'https://banner-test.invalid/'

        def serve(route: 'Route') -> None:
            request = urlsplit(route.request.url)
            types = {'.html': 'text/html', '.css': 'text/css', '.mjs': 'text/javascript'}
            path = DOCS / request.path.removeprefix('/')
            if route.request.url.startswith(origin) and path.parent == DOCS and path.suffix in types and path.is_file():
                route.fulfill(path=path, content_type=types[path.suffix])
            else:
                route.abort()

        with sync_playwright() as playwright, playwright.chromium.launch(
            args=['--disable-background-networking', '--host-resolver-rules=MAP * ~NOTFOUND'],
        ) as browser:
            page = browser.new_page(viewport={'width': 375, 'height': 850}, color_scheme='dark',
                                    reduced_motion='reduce', locale='en-US', service_workers='block')
            page.route('**/*', serve)
            page.add_init_script("window.cspViolations = []; addEventListener('securitypolicyviolation', "
                                 "event => window.cspViolations.push(event.violatedDirective));")
            page.goto(f'{origin}index.html')
            page.locator('#local-setup > summary').click()
            banner = page.locator('#input-error')
            repo = page.locator('#repo')
            alert = banner.get_by_role('alert')
            expect(banner.locator('svg')).to_be_hidden()
            repo.fill('invalid!')
            expect(banner).to_have_attribute('data-tone', 'error')
            expect(alert).to_contain_text('Enter a valid GitHub')
            expect(banner.locator('svg')).to_be_visible()
            page.locator('#locale').select_option('pt-BR')
            expect(alert).to_contain_text('Informe um proprietário')
            self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
            repo.fill('fixture-owner/private-radar')
            expect(alert).to_be_empty()
            expect(banner.locator('svg')).to_be_hidden()
            self.assertEqual(banner.evaluate('(node) => node.getBoundingClientRect().height'), 0)
            expect(page.locator('#repo-preview').get_by_role('status')).to_have_text('fixture-owner/private-radar')
            self.assertEqual(page.evaluate('window.cspViolations'), [])

            # Exercise the shared renderer against every real page, including tones that need a network fixture.
            axe = (DOCS.parent / 'tests/vendor/axe-4.11.1.min.js').read_text(encoding='utf-8')
            for path, target in (('index.html', '#status'), ('jobs.html', '#session-status'),
                                 ('profile.html', '#status')):
                with self.subTest(page=path):
                    page.goto(f'{origin}{path}')
                    if path == 'index.html':
                        page.locator('#local-setup > summary').click()
                    page.evaluate(axe)
                    banner = page.locator(target)
                    expect(banner).to_have_attribute('data-tone', '')
                    self.assertEqual(banner.evaluate('(node) => node.offsetHeight'), 0)
                    for scheme in ('light', 'dark'):
                        page.emulate_media(color_scheme=scheme, reduced_motion='reduce')
                        for tone in ('info', 'success', 'warning', 'error', 'progress'):
                            with self.subTest(scheme=scheme, tone=tone):
                                payload = '<em>Fixture message</em> ' + 'x' * 120
                                banner.evaluate('''async (node, [message, tone]) => {
                                    const {renderStatusBanner} = await import('./status-banner.mjs');
                                    renderStatusBanner(node, message, tone);
                                }''', [payload, tone])
                                region = (
                                    banner.get_by_role('alert') if tone == 'error' else banner.get_by_role('status')
                                )
                                expect(region).to_have_text(payload)
                                expect(banner.locator('em')).to_have_count(0)
                                animations = banner.locator('svg').evaluate('node => node.getAnimations().length')
                                self.assertEqual(animations, 0)
                                self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
                                self.assertEqual(page.evaluate('''async selector => (await axe.run(selector, {
                                    runOnly: ['color-contrast'],
                                })).violations.map(item => item.id)''', target), [])
                    self.assertEqual(page.evaluate('window.cspViolations'), [])
