"""Opt-in Chromium tests for local GitHub-compatible sealed boxes."""

from __future__ import annotations

import base64
import os
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import Page, Route

DOCS = Path(__file__).resolve().parents[1] / "docs"
ORIGIN = "https://seal-test.invalid"
SCRIPTS = {
    "/seal-secret.mjs",
    "/vendor/libsodium-0.8.4/libsodium.js",
    "/vendor/libsodium-0.8.4/libsodium-wrappers.js",
}


@unittest.skipUnless(os.environ.get("RUN_BROWSER_SEALED_BOX") == "1", "requires opt-in Chromium")
class BrowserSealedBoxTests(unittest.TestCase):
    def setUp(self) -> None:
        from playwright.sync_api import sync_playwright

        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        context = browser.new_context(service_workers="block")
        self.addCleanup(context.close)
        self.page: Page = context.new_page()
        self.unexpected_requests: list[str] = []
        self.block_wrapper = False
        context.route("**/*", self.route)
        self.page.goto(ORIGIN)
        self.addCleanup(lambda: self.assertEqual(self.unexpected_requests, []))

    def route(self, route: Route) -> None:
        url = route.request.url
        if url == f"{ORIGIN}/":
            route.fulfill(
                content_type="text/html",
                body="<!doctype html><title>Sealed-box test</title>",
                headers={"Content-Security-Policy": "default-src 'none'; script-src 'self'"},
            )
        elif url.startswith(ORIGIN) and (path := url.removeprefix(ORIGIN)) in SCRIPTS:
            file = DOCS / path.lstrip("/")
            if self.block_wrapper and file.name == "libsodium-wrappers.js":
                route.abort()
            elif file.is_file():
                route.fulfill(content_type="text/javascript", path=file)
            else:
                route.fulfill(status=404, body="Missing local module")
        else:
            self.unexpected_requests.append(url)
            route.abort()

    def test_seals_with_fresh_randomness_and_pynacl_decrypts_utf8(self) -> None:
        from nacl.public import PrivateKey, SealedBox

        key = PrivateKey.generate()
        public_key = base64.b64encode(bytes(key.public_key)).decode("ascii")
        value = "synthetic secret 🔒 com acentuação\n"
        results = self.page.evaluate(
            """async ([value, key]) => {
                const { sealSecret } = await import('/seal-secret.mjs');
                return await Promise.all([sealSecret(value, key), sealSecret(value, key)]);
            }""",
            [value, public_key],
        )
        self.assertNotEqual(results[0], results[1])
        for ciphertext in results:
            self.assertEqual(SealedBox(key).decrypt(base64.b64decode(ciphertext, validate=True)), value.encode())

    def test_bad_keys_and_nonstring_values_fail_closed(self) -> None:
        from nacl.public import PrivateKey

        key = base64.b64encode(bytes(PrivateKey.generate().public_key)).decode("ascii")
        rejected = self.page.evaluate(
            """async key => {
                const { sealSecret } = await import('/seal-secret.mjs');
                const invalid = [[1, key], ['x', null], ['x', '?!'], ['x', 'AAAA'],
                    ['x', key.slice(0, -1)], ['x', ' ' + key], ['x', 'A'.repeat(43) + '=']];
                const results = await Promise.allSettled(invalid.map(args => sealSecret(...args)));
                return results.every(result => result.status === 'rejected');
            }""",
            key,
        )
        self.assertIs(rejected, True)

    def test_missing_local_wrapper_fails_closed(self) -> None:
        from nacl.public import PrivateKey

        self.block_wrapper = True
        key = base64.b64encode(bytes(PrivateKey.generate().public_key)).decode("ascii")
        error = self.page.evaluate(
            """async key => {
                const { sealSecret } = await import('/seal-secret.mjs');
                try { await sealSecret('synthetic secret', key); }
                catch (error) { return error.message; }
                return null;
            }""",
            key,
        )
        self.assertEqual(error, "sealed-box-failed")
