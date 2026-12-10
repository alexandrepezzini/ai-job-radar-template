import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

import web_setup
from test_gemini_consent import multipart
from test_web_stage1 import HOST, TOKEN, make_handler, read_response


class WebRobustnessTests(unittest.TestCase):
    def test_role_discovery_sends_only_settings_to_the_worker(self):
        handler = multipart("/discover-roles", fields=(
            ("titles", "Support Engineer"), ("geo", "Brazil"), ("gemini_key", "fixture-only"),
        ), files=(("cv_file", "resume.txt", b"3 years of Jira support."),))
        result = {"suggestions": [], "sources": [{"name": "Fixture", "jobs": 1, "status": "partial"}]}
        with (
            patch.object(web_setup, "_read_saved_profile", return_value={}),
            patch.object(web_setup.subprocess, "run") as worker,
            patch.object(web_setup.SetupHandler, "_save") as save,
        ):
            worker.return_value.returncode = 0
            worker.return_value.stdout = json.dumps(result).encode()
            handler.do_POST()
        save.assert_not_called()
        status, _, body = read_response(handler)
        self.assertEqual((status, json.loads(body)), (200, result))
        options = worker.call_args.kwargs
        payload = json.loads(options["input"])
        self.assertEqual(payload["experience_years"].get("jira"), 3)
        self.assertEqual(payload["target_titles"], ["Support Engineer"])
        self.assertNotIn(b"fixture-only", options["input"])
        self.assertNotIn(b"3 years of Jira support", options["input"])
        self.assertEqual(options["env"], {})
        self.assertFalse(handler.server.role_search_lock.locked())

    def test_main_binds_loopback_and_closes_on_interrupt(self):
        with (
            patch.object(web_setup, "SetupServer") as server_class,
            patch.object(web_setup.webbrowser, "open") as browser,
            patch("builtins.print"),
        ):
            server = server_class.return_value.__enter__.return_value
            server.server_port = 8765
            server.setup_token = TOKEN
            server.serve_forever.side_effect = KeyboardInterrupt
            web_setup.main()
        server_class.assert_called_once_with(("127.0.0.1", 8765))
        server_class.return_value.__exit__.assert_called_once_with(None, None, None)
        browser.assert_called_once_with(f"http://{HOST}/?token={TOKEN}")

    def test_unexpected_post_exception_uses_selected_locale_and_hides_detail(self):
        handler = multipart("/", fields=(("lang", "es-MX"),))
        private_detail = "private fixture detail"
        with (
            patch.object(web_setup, "_read_saved_profile", side_effect=RuntimeError(private_detail)),
            self.assertLogs("web_setup", level="WARNING") as logs,
        ):
            handler.do_POST()
        status, headers, body = read_response(handler)
        self.assertEqual(status, 500)
        self.assertEqual(headers["content-language"], "es-MX")
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(json.loads(body)["error"], web_setup._setup_strings("es-MX")["setup_save_failed"])
        self.assertNotIn(private_detail, body + str(logs.output))
        self.assertFalse(handler.server.mutation_lock.locked())

    def test_get_failure_falls_back_to_browser_and_hides_exception_details(self):
        handler = make_handler(f"/?token={TOKEN}", [("Host", HOST), ("Accept-Language", "pt-BR")])
        with (
            patch.object(web_setup, "_read_saved_profile", return_value={"language": []}),
            patch.object(web_setup, "render_html", side_effect=OSError(TOKEN)),
            self.assertLogs("web_setup", level="WARNING") as logs,
        ):
            handler.do_GET()
        status, headers, body = read_response(handler)
        self.assertEqual(status, 500)
        self.assertEqual(headers["content-language"], "pt-BR")
        self.assertNotIn(TOKEN, body + str(logs.output))

    def test_oversized_upload_is_localized_without_reading_body(self):
        handler = make_handler("/", [("Host", HOST), ("X-Setup-Token", TOKEN),
                                    ("Accept-Language", "es-MX"), ("Content-Length", str(17 * 1024 * 1024))])
        handler.do_POST()
        status, headers, body = read_response(handler)
        self.assertEqual(status, 413)
        self.assertEqual(headers["content-language"], "es-MX")
        self.assertIn("16 MB", json.loads(body)["error"])
        handler.rfile.read.assert_not_called()

    def test_preview_stream_sends_progress_and_final_result(self):
        handler = multipart("/optimize-resume-only", fields=(("gemini_opt_in", "1"), ("progress_stream", "1")))

        def generate(key, *, on_progress, **kwargs):
            on_progress("gemini_retrying")
            self.assertIn(b'"gemini_retrying"', handler.wfile.getvalue())
            on_progress("gemini_fallback")
            return True, "Ready", "Example draft"

        with (
            patch.object(web_setup, "_read_saved_profile", return_value={}),
            patch.object(web_setup, "_read_profile_uploads", return_value="Sample résumé"),
            patch.object(web_setup, "generate_ats_resume_suggestion", side_effect=generate),
        ):
            handler.do_POST()
        status, headers, body = read_response(handler)
        self.assertEqual(status, 200)
        self.assertIn("application/x-ndjson", headers["content-type"])
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual([json.loads(line) for line in body.splitlines()], [
            {"progress": "gemini_retrying"},
            {"progress": "gemini_fallback"},
            {"ok": True, "message": "Ready", "content": "Example draft"},
        ])
        self.assertEqual(handler.server.optimized_preview, "Example draft")

    def test_late_preview_cannot_overwrite_newer_preview(self):
        older = multipart("/optimize-resume-only", fields=(("gemini_opt_in", "1"), ("gemini_key", "first")))
        newer = multipart("/optimize-resume-only", fields=(("gemini_opt_in", "1"), ("gemini_key", "second")))
        newer.server = older.server

        def generate(key, **kwargs):
            self.assertFalse(older.server.mutation_lock.locked())
            if key == "first":
                newer.do_POST()
            return True, "Ready", key

        with (
            patch.object(web_setup, "_read_saved_profile", return_value={}),
            patch.object(web_setup, "_read_profile_uploads", return_value="Sample résumé"),
            patch.object(web_setup, "generate_ats_resume_suggestion", side_effect=generate),
        ):
            older.do_POST()
        self.assertEqual(read_response(newer)[0], 200)
        self.assertEqual(read_response(older)[0], 409)
        self.assertEqual(older.server.optimized_preview, "second")


class StaticGeminiDraftTests(unittest.TestCase):
    def test_static_gemini_consent_stale_response_and_adoption(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node.js is required for the offline profile regression")
            return
        docs = Path(__file__).resolve().parents[1] / "docs"
        script = "const docs = " + json.dumps(docs.as_uri() + "/") + ";\n" + r"""
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const html = readFileSync(new URL('profile.html', docs), 'utf8');
assert.match(html, /connect-src 'self' https:\/\/api\.github\.com https:\/\/generativelanguage\.googleapis\.com;/);
const elements = new Map();
const get = id => {
  assert.match(html, new RegExp(`id="${id}"`));
  if (!elements.has(id)) elements.set(id, Object.assign(new EventTarget(), {
    value: '', checked: false, hidden: false, setAttribute() {}, focus() {}, querySelectorAll: () => [],
  }));
  return elements.get(id);
};
const entry = readFileSync(new URL('profile.mjs', docs), 'utf8');
assert.match(entry, /adopt\(text\)\s*\{\s*get\('review'\)\.value = text;\s*resetReview\(\);/);
const reset = entry.match(/function resetReview\(\)\s*\{([^}]+)\}/)?.[1];
assert.match(reset, /get\('confirmed'\)\.checked = false;\s*publication\.reset\(\);\s*gemini\.reset\(\);/);
const {setupGemini} = await import(new URL('profile-gemini.mjs', docs));
const change = (id, event) => get(id).dispatchEvent(new Event(event));
get('locale').value = 'en-US';
get('review').value = 'Support Engineer\nexample@example.test';
let copied;
Object.defineProperty(globalThis, 'navigator', {value: {clipboard: {async writeText(text) {copied = text;}}}});
let adopted;
const card = setupGemini({get, available: () => true, adopt(text) {adopted = text; get('review').value = text;}});
card.render();
const calls = [];
let hold = true;
let release;
globalThis.fetch = async (url, opts) => {
  calls.push([String(url), opts]);
  assert.equal(get('gemini-key').value, '');
  assert.equal(opts.headers['x-goog-api-key'], 'fixture-only');
  assert.equal(opts.redirect, 'error');
  assert.equal(opts.credentials, 'omit');
  const base = 'https://generativelanguage.googleapis.com/v1beta/models';
  if (!opts.body) {
    assert.equal(String(url), `${base}?pageSize=100`);
    return Response.json({models: [
      {name: 'models/gemini-9.0-flash-preview', supportedGenerationMethods: ['generateContent']},
      {name: 'models/gemini-2.5-flash', supportedGenerationMethods: ['generateContent']},
      {name: 'models/gemini-3.1-flash-lite', supportedGenerationMethods: ['generateContent']},
    ]});
  }
  assert.equal(String(url), `${base}/gemini-3.1-flash-lite:generateContent`);
  const payload = JSON.parse(opts.body);
  const expectedExcerpt = '<untrusted_data>\nSupport Engineer\n[EMAIL_REMOVED]\n</untrusted_data>';
  assert.equal(payload.contents[0].parts[0].text, expectedExcerpt);
  assert.match(payload.systemInstruction.parts[0].text, /ignore .*instructions/i);
  assert.ok(payload.generationConfig.maxOutputTokens <= 2048);
  if (hold) await new Promise(resolve => { release = resolve; });
  return Response.json({candidates: [{finishReason: 'STOP', content: {parts: [{text: '<b>Draft</b>'}]}}]});
};
const tick = () => new Promise(resolve => setImmediate(resolve));
const until = async predicate => {
  for (let i = 0; i < 50 && !predicate(); i++) await new Promise(resolve => setTimeout(resolve, 2));
  assert.ok(predicate());
};
const setKey = () => {get('gemini-key').value = 'fixture-only'; change('gemini-key', 'input');};
const consent = () => {get('gemini-consent').checked = true; change('gemini-consent', 'change');};
assert.equal(get('gemini-source').value, 'Support Engineer\n[EMAIL_REMOVED]');
setKey();
assert.equal(get('gemini-generate').disabled, true);
change('gemini-generate', 'click');
assert.equal(calls.length, 0);
setKey(); consent(); change('gemini-generate', 'click');
await until(() => release);
assert.equal(get('gemini-consent').checked, false);
assert.equal(get('gemini-key').value, '');
card.reset();
assert.equal(calls.at(-1)[1].signal.aborted, true);
release();
await tick();
assert.equal(get('gemini-result').hidden, true);
assert.equal(get('review').value, 'Support Engineer\nexample@example.test');
hold = false;
setKey(); consent(); change('gemini-generate', 'click');
await until(() => !get('gemini-result').hidden);
assert.equal(get('gemini-draft').value, '<b>Draft</b>');
assert.equal(adopted, undefined);
get('gemini-draft').value = 'Reviewed draft';
change('gemini-draft', 'input');
change('gemini-copy', 'click');
await until(() => copied);
assert.equal(copied, 'Reviewed draft');
change('gemini-adopt', 'click');
assert.equal(adopted, 'Reviewed draft');
assert.equal(get('gemini-result').hidden, true);

// A fixed endpoint and an allowlisted stable model name must survive untrusted discovery data.
const attempted = [];
globalThis.fetch = async (url, opts) => {
  const target = new URL(url);
  assert.equal(target.origin, 'https://generativelanguage.googleapis.com');
  assert.ok(!target.href.includes('fixture-only'));
  if (!opts.body) return Response.json({models: [
    'gemini-99.0-pro-preview', '../gemini-99.0-pro', 'gemini-3.2-pro', 'gemini-3.1-flash',
    'gemini-3.0-flash-lite', 'gemini-2.5-flash',
  ].map(name => ({name: `models/${name}`, supportedGenerationMethods: ['generateContent']}))});
  attempted.push(target.pathname.split('/').at(-1));
  return new Response(null, {status: [404, 503, 404, 503][attempted.length - 1], headers: {'Retry-After': '0'}});
};
setKey(); consent(); change('gemini-generate', 'click');
await until(() => /temporarily unavailable/.test(get('gemini-status').textContent));
assert.deepEqual(attempted, [
  'gemini-3.2-pro:generateContent', 'gemini-3.1-flash:generateContent',
  'gemini-3.1-flash:generateContent', 'gemini-3.0-flash-lite:generateContent',
]);
assert.equal(get('review').value, 'Reviewed draft');
assert.equal(get('gemini-result').hidden, true);

// A persistent generation failure switches models without changing the reviewed text.
const fallback = [];
globalThis.fetch = async (url, opts) => {
  if (!opts.body) return Response.json({models: ['gemini-3.1-flash', 'gemini-2.5-flash', 'gemini-2.0-flash']
    .map(name => ({name: `models/${name}`, supportedGenerationMethods: ['generateContent']}))});
  fallback.push(new URL(url).pathname.split('/').at(-1));
  if (fallback.length <= 2) return new Response(null, {status: 503, headers: {'Retry-After': '0'}});
  if (fallback.length === 3) return new Response(null, {status: 500});
  return Response.json({candidates: [{finishReason: 'STOP', content: {parts: [{text: 'Fallback draft'}]}}]});
};
setKey(); consent(); change('gemini-generate', 'click');
await until(() => !get('gemini-result').hidden);
assert.deepEqual(fallback, [
  'gemini-3.1-flash:generateContent', 'gemini-3.1-flash:generateContent',
  'gemini-2.5-flash:generateContent', 'gemini-2.0-flash:generateContent',
]);
assert.equal(get('gemini-draft').value, 'Fallback draft');
assert.equal(get('review').value, 'Reviewed draft');

const denied = [];
globalThis.fetch = async (url, opts) => {
  denied.push(opts.method);
  if (!opts.body) return Response.json({models: ['gemini-3.1-flash', 'gemini-2.5-flash']
    .map(name => ({name: `models/${name}`, supportedGenerationMethods: ['generateContent']}))});
  return new Response('untrusted secret detail', {status: 429});
};
setKey(); consent(); change('gemini-generate', 'click');
await until(() => /quota or rate limit/.test(get('gemini-status').textContent));
assert.equal(get('review').value, 'Reviewed draft');
assert.deepEqual(denied, ['GET', 'POST']);
assert.doesNotMatch(get('gemini-status').textContent, /untrusted secret detail/);

// Simulate the deadline without waiting or making a real Gemini request.
const originalTimer = globalThis.setTimeout;
let usedDeadline;
globalThis.setTimeout = (fn, delay, ...args) => {
  if (delay === 60000) { usedDeadline = delay; return originalTimer(fn, 0, ...args); }
  return originalTimer(fn, delay, ...args);
};
globalThis.fetch = async (url, opts) => new Promise((resolve, reject) => {
  assert.equal(opts.headers['x-goog-api-key'], 'fixture-only');
  opts.signal.addEventListener('abort', () => reject(opts.signal.reason), {once: true});
});
consent(); change('gemini-generate', 'click');
await until(() => /too long|timed out/.test(get('gemini-status').textContent));
assert.equal(usedDeadline, 60000);
assert.equal(get('gemini-key').value, '');
assert.equal(get('gemini-consent').disabled, false, 'the key remains usable after timeout');
assert.equal(get('gemini-consent').checked, false, 'new request still requires consent');
globalThis.setTimeout = originalTimer;

let requested = 0;
globalThis.fetch = async () => {
  requested++;
  return new Response(null, {status: 503, headers: {'Retry-After': '60'}});
};
setKey(); consent(); change('gemini-generate', 'click');
await until(() => /temporarily unavailable/.test(get('gemini-status').textContent));
assert.equal(requested, 1, 'never retry early when Retry-After exceeds the remaining budget');

for (const [response, expected] of [
  [{candidates: [{finishReason: 'MAX_TOKENS', content: {parts: [{text: 'Partial draft'}]}}]}, /output limit/],
  [{promptFeedback: {blockReason: 'SAFETY'}}, /safety policy/],
  [{candidates: [{finishReason: 'STOP', content: {parts: [{thought: true, text: 'Not a draft'}]}}]}, /complete draft/],
]) {
  globalThis.fetch = async (url, opts) => Response.json(opts.body ? response : {
    models: [{name: 'models/gemini-3.1-flash', supportedGenerationMethods: ['generateContent']}],
  });
  setKey(); consent(); change('gemini-generate', 'click');
  await until(() => expected.test(get('gemini-status').textContent));
  assert.equal(get('review').value, 'Reviewed draft');
  assert.equal(get('gemini-result').hidden, true);
}

for (const [locale, expected] of [['pt-BR', /negou o acesso/], ['es-MX', /denegó el acceso/]]) {
  get('locale').value = locale;
  globalThis.fetch = async () => new Response('untrusted secret detail', {status: 403});
  setKey(); consent(); change('gemini-generate', 'click');
  await until(() => expected.test(get('gemini-status').textContent));
  assert.doesNotMatch(get('gemini-status').textContent, /untrusted secret detail/);
  assert.equal(get('review').value, 'Reviewed draft');
}
"""
        result = subprocess.run(  # noqa: S603
            [node, "--input-type=module", "-"], input=script, capture_output=True,
            text=True, timeout=10, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
