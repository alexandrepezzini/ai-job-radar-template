"""Semantic banner contracts for all GitHub Pages entry points."""

import os
import re
import unittest
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

if TYPE_CHECKING:
    from playwright.sync_api import Route

DOCS = Path(__file__).resolve().parents[1] / 'docs'
BANNERS = {
    'index.html': {'privacy-status'},
    'setup.html': {'status', 'repo-preview', 'input-error'},
    'jobs.html': {'session-status', 'jobs-status', 'audit-status', 'token-session-status'},
    'profile.html': {'status', 'publication-status', 'gemini-status', 'gemini-action-status',
                     'gemini-session-status', 'ats-status', 'token-copy-status', 'parsed-repository',
                     'verified-destination', 'session-token-status', 'notify-session-status', 'scan-progress'},
    'ats-optimizer.html': {'diagnostic-panel', 'tailor-status', 'gemini-session-status', 'coach-status', 'sim-status'},
}


class StatusBannerMarkupTests(unittest.TestCase):
    def test_pages_use_shared_styles_and_semantic_markup(self) -> None:
        html_pages = sorted(path.name for path in DOCS.glob('*.html'))
        self.assertEqual(set(html_pages), set(BANNERS))
        for path, ids in BANNERS.items():
            with self.subTest(page=path):
                page = BeautifulSoup((DOCS / path).read_text(encoding='utf-8'), 'html.parser')
                self.assertIsNotNone(page.select_one('link[rel=stylesheet][href="status-banner.css"]'))
                found_ids = {tag.get('id') for tag in page.select('.status-banner')}
                self.assertEqual(found_ids, ids)
                for banner_id in ids:
                    with self.subTest(banner=banner_id):
                        banner = page.select_one(f'#{banner_id}.status-banner')
                        if banner is None:
                            self.fail(f'Missing banner {banner_id}')
                        self.assertIsNotNone(banner.select_one('svg[aria-hidden=true][focusable=false] path'))
                        self.assertIsNotNone(banner.select_one('[role=status]'))
                        self.assertIsNotNone(banner.select_one('[role=alert]'))
                        self.assertNotIn('hidden', banner.attrs)

    def test_status_banner_css_scopes_icon_column_to_svg_present(self) -> None:
        css = (DOCS / 'status-banner.css').read_text(encoding='utf-8')
        base_match = re.search(
            r"\.status-banner\[data-tone\]:not\(\[data-tone=''\]\)\s*\{([^}]*)\}",
            css,
        )
        self.assertIsNotNone(base_match)
        if base_match is not None:
            self.assertIn('grid-template-columns: minmax(0, 1fr);', base_match.group(1))
            self.assertNotIn('1.25rem', base_match.group(1))
        svg_match = re.search(
            r"\.status-banner\[data-tone\]:not\(\[data-tone=''\]\):has\(>\s*svg\)\s*\{([^}]*)\}",
            css,
        )
        self.assertIsNotNone(svg_match)
        if svg_match is not None:
            self.assertIn('grid-template-columns: 1.25rem minmax(0, 1fr);', svg_match.group(1))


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
            page.goto(f'{origin}setup.html')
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
            for path, target in (('setup.html', '#status'), ('jobs.html', '#session-status'),
                                 ('profile.html', '#status'), ('ats-optimizer.html', '#diagnostic-panel')):
                with self.subTest(page=path):
                    page.goto(f'{origin}{path}')
                    if path == 'setup.html':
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
                                self.assertGreaterEqual(
                                    region.evaluate('node => node.getBoundingClientRect().width'),
                                    160,
                                )
                                animations = banner.locator('svg').evaluate('node => node.getAnimations().length')
                                self.assertEqual(animations, 0)
                                self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
                                self.assertEqual(page.evaluate('''async selector => (await axe.run(selector, {
                                    runOnly: ['color-contrast'],
                                })).violations.map(item => item.id)''', target), [])
                    # Even an iconless .status-banner must never collapse its text into a 1.25rem icon column.
                    iconless_width = page.evaluate('''async () => {
                        const div = document.createElement('div');
                        div.className = 'status-banner';
                        div.dataset.tone = '';
                        const s = document.createElement('span');
                        s.setAttribute('role', 'status');
                        const a = document.createElement('span');
                        a.setAttribute('role', 'alert');
                        div.append(s, a);
                        document.querySelector('main').append(div);
                        const {renderStatusBanner} = await import('./status-banner.mjs');
                        renderStatusBanner(div, 'Gemini could not provide a complete draft.', 'error');
                        const width = a.getBoundingClientRect().width;
                        div.remove();
                        return width;
                    }''')
                    self.assertGreaterEqual(iconless_width, 160)
                    self.assertEqual(page.evaluate('window.cspViolations'), [])
