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
  if (!elements.has(id)) {
    const regions = {status: {textContent: ''}, alert: {textContent: ''}};
    const attributes = new Map();
    const path = {
      getAttribute: name => attributes.get(name), setAttribute: (name, value) => attributes.set(name, value),
    };
    elements.set(id, Object.assign(new EventTarget(), {
      value: '', checked: false, hidden: false, attributes, dataset: {},
      setAttribute(name, value) {this.attributes.set(name, value);}, focus() {}, querySelectorAll: () => [],
      querySelector: selector => selector === 'svg path' ? path : regions[selector.split('"')[1]],
    }));
    if (/gemini-(?:action-)?status$/.test(id)) Object.defineProperty(elements.get(id), 'textContent', {
      get: () => regions.status.textContent + regions.alert.textContent,
    });
  }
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
  assert.equal(payload.generationConfig.maxOutputTokens, 8192);
  assert.equal(payload.generationConfig.thinkingConfig, undefined);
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
assert.match(html, /id="gemini-generate"[^>]*>[^<]+<\/button>\s*<button id="gemini-roles"[^>]*>[^<]+<\/button>/);
assert.match(html, /id="gemini-roles"[^>]*>[^<]+<\/button>\s*<\/div>\s*<\/div>\s*<div id="gemini-status"/);
assert.match(html, /id="gemini-status"[^>]*>[^\n]*<\/div>\s*<div id="gemini-session"/);
assert.match(html, /id="gemini-draft" class="document-sheet"[^>]*maxlength="32000"/);
assert.match(html, /<\/main>\s*<[^>]+id="gemini-print-sheet"[^>]+hidden/);
const edited = '  Reviewed draft\n\n <img src=x onerror=alert(1)> fixture@example.test\n';
const reviewBeforeEdit = get('review').value;
const callsBeforeExport = calls.length;
get('confirmed').checked = true;
get('gemini-draft').value = edited;
change('gemini-draft', 'input');
let blob, downloaded, revoked, removed;
const preview = get('gemini-print-sheet');
const classes = new Set();
const win = Object.assign(new EventTarget(), {print() {
  assert.ok(classes.has('printing-gemini'));
  assert.equal(preview.hidden, false);
  assert.equal(get('gemini-print-title').textContent, 'Résumé draft');
  assert.equal(get('gemini-print-text').textContent, edited);
}});
globalThis.window = win;
globalThis.document = {
  body: {classList: {add: value => classes.add(value), remove: value => classes.delete(value)}, append() {}},
  createElement(tag) {
    assert.equal(tag, 'a');
    return {click() {downloaded = [this.download, this.href];}, remove() {removed = true;}};
  },
};
URL.createObjectURL = value => {blob = value; return 'blob:fixture';};
URL.revokeObjectURL = href => {revoked = href;};
const editTimer = globalThis.setTimeout;
globalThis.setTimeout = (fn, delay, ...args) => editTimer(fn, delay === 1000 ? 0 : delay, ...args);
change('gemini-download-md', 'click');
await until(() => revoked);
assert.deepEqual(downloaded, ['resume_draft.md', 'blob:fixture']);
assert.equal(blob.type, 'text/markdown;charset=utf-8');
assert.equal(await blob.text(), edited);
assert.equal(revoked, 'blob:fixture');
assert.equal(removed, true);
assert.match(get('gemini-action-status').textContent, /download/);
globalThis.setTimeout = editTimer;
change('gemini-print', 'click');
assert.ok(classes.has('printing-gemini'));
win.dispatchEvent(new Event('afterprint'));
assert.equal(preview.hidden, true);
assert.equal(get('gemini-print-text').textContent, '');
assert.equal(classes.size, 0);
for (const [locale, title] of [['pt-BR', 'Rascunho de currículo'], ['es-MX', 'Borrador de currículum']]) {
  get('locale').value = locale;
  win.print = () => assert.equal(get('gemini-print-title').textContent, title);
  change('gemini-print', 'click');
  win.dispatchEvent(new Event('afterprint'));
  assert.equal(preview.hidden, true);
  assert.equal(get('gemini-print-text').textContent, '');
  assert.equal(classes.size, 0);
}
get('locale').value = 'en-US';
win.print = () => {throw Error('fixture exception');};
change('gemini-print', 'click');
assert.match(get('gemini-action-status').textContent, /Could not open/);
assert.doesNotMatch(get('gemini-action-status').textContent, /fixture exception/);
assert.equal(preview.hidden, true);
assert.equal(get('gemini-print-text').textContent, '');
assert.equal(classes.size, 0);
assert.equal(calls.length, callsBeforeExport);
assert.equal(get('review').value, reviewBeforeEdit);
assert.equal(get('confirmed').checked, true);
change('gemini-copy', 'click');
await until(() => copied);
assert.equal(copied, edited);
change('gemini-adopt', 'click');
assert.equal(adopted, 'Reviewed draft\n\n <img src=x onerror=alert(1)> [EMAIL_REMOVED]');
assert.equal(get('gemini-result').hidden, true);
get('review').value = 'Reviewed draft';

// All model names here are synthetic catalog fixtures, not availability claims.
const catalogModel = (name, methods = ['generateContent']) => ({
  name: `models/${name}`, supportedGenerationMethods: methods,
});
const goodDraft = () => Response.json({
  candidates: [{finishReason: 'STOP', content: {parts: [{text: 'Fallback draft'}]}}],
});
const busy = () => get('gemini-controls').attributes.get('aria-busy');
const attempted = [];
let pages = 0;
globalThis.fetch = async (url, opts) => {
  const target = new URL(url);
  assert.equal(target.origin, 'https://generativelanguage.googleapis.com');
  assert.ok(!target.href.includes('fixture-only'));
  if (!opts.body) {
    pages++;
    assert.equal(target.searchParams.get('pageToken'), pages === 1 ? null : `fixture/?&${pages}`);
    const fixtures = [
      ['gemini-3-flash-preview', 'gemini-2.5-flash', 'gemini-9.0-pro-preview', 'gemini-4-flash-image',
        'gemini-4-flash-preview-native-audio', '../gemini-4-flash', 'gemini-3.7-pro'],
      ['gemini-3.8-flash', 'gemini-3.6-flash'],
      ['gemini-3.5-flash-lite', 'gemini-4-hydrogen', 'gemini-4-pro'],
    ];
    assert.ok(pages <= fixtures.length);
    return Response.json({models: [...fixtures[pages - 1].map(name => catalogModel(name)),
      catalogModel('gemini-4.9-flash', ['countTokens'])], nextPageToken: `fixture/?&${pages + 1}`});
  }
  assert.equal(busy(), 'true');
  const model = target.pathname.split('/').at(-1).replace(/:generateContent$/, '');
  attempted.push(model);
  const config = JSON.parse(opts.body).generationConfig;
  if (model === 'gemini-3-flash-preview') assert.deepEqual(config.thinkingConfig, {thinkingLevel: 'minimal'});
  else assert.equal(config.thinkingConfig, undefined);
  if (attempted.length < 5) {
    return new Response('untrusted secret detail', {status: [404, 429, 503, 500][attempted.length - 1],
      headers: {'Retry-After': '600'}});
  }
  return goodDraft();
};
setKey(); consent(); change('gemini-generate', 'click');
await until(() => !get('gemini-result').hidden);
assert.equal(pages, 3);
assert.deepEqual(attempted, [
  'gemini-3.8-flash', 'gemini-3.6-flash', 'gemini-3.5-flash-lite', 'gemini-3-flash-preview', 'gemini-4-hydrogen',
]);
assert.equal(get('gemini-draft').value, 'Fallback draft');
assert.equal(get('review').value, 'Reviewed draft');
assert.equal(busy(), 'false');

// Long drafts remain usable on eligible models with or without a known thinking level.
const largeDraft = '経験を活かす実務の詳細。\n'.repeat(2200).trim();
for (const model of ['gemini-3-flash-preview', 'gemini-4-hydrogen']) {
  globalThis.fetch = async (url, opts) => {
    if (!opts.body) return Response.json({models: [catalogModel(model)]});
    assert.match(String(url), new RegExp(`/${model}:generateContent$`));
    const config = JSON.parse(opts.body).generationConfig;
    assert.equal(config.maxOutputTokens, 8192);
    const thinking = model === 'gemini-3-flash-preview' ? {thinkingLevel: 'minimal'} : undefined;
    assert.deepEqual(config.thinkingConfig, thinking);
    return Response.json({candidates: [{finishReason: 'STOP', content: {parts: [{text: largeDraft}]}}]});
  };
  consent(); change('gemini-generate', 'click');
  await until(() => !get('gemini-result').hidden);
  assert.equal(get('gemini-draft').value, largeDraft);
}

// Unlisted or ineligible models must never receive the excerpt, even when no eligible model exists.
let posts = 0;
globalThis.fetch = async (url, opts) => {
  if (opts.body) {posts++; return goodDraft();}
  return Response.json({models: [
    catalogModel('gemini-3.8-flash', ['countTokens']), catalogModel('gemini-4-hydrogen', null),
    catalogModel('gemini-2.5-pro'), catalogModel('gemini-2.5-flash-unknown'),
    catalogModel('gemini-4-flash-image'), catalogModel('gemini-5-flash'),
    catalogModel('gemini-4-flash\n'), catalogModel('gemini-4-flash/extra'),
  ]});
};
consent(); change('gemini-generate', 'click');
await until(() => /complete draft/.test(get('gemini-status').textContent));
assert.equal(posts, 0);
assert.equal(busy(), 'false');

const denied = [];
globalThis.fetch = async (url, opts) => {
  denied.push(opts.method);
  if (!opts.body) return Response.json({models: ['gemini-3.1-flash', 'gemini-4-flash']
    .map(name => catalogModel(name))});
  return new Response('untrusted secret detail', {status: 429});
};
setKey(); consent(); change('gemini-generate', 'click');
await until(() => /quota or rate limit/.test(get('gemini-status').textContent));
assert.equal(get('review').value, 'Reviewed draft');
assert.deepEqual(denied, ['GET', 'POST', 'POST']);
assert.doesNotMatch(get('gemini-status').textContent, /untrusted secret detail/);

// A stalled request or response body must release the attempt budget and allow the next model.
const originalTimer = globalThis.setTimeout;
const budgets = [];
globalThis.setTimeout = (fn, delay, ...args) => {
  if (delay > 100 && delay < 90000) {budgets.push(delay); delay = 0;}
  return originalTimer(fn, delay, ...args);
};
let stalledSignal;
let streamCanceled = false;
for (const stallAtBody of [false, true]) {
  stalledSignal = undefined;
  globalThis.fetch = async (url, opts) => {
    if (!opts.body) return Response.json({models: [catalogModel('gemini-3.8-flash'), catalogModel('gemini-4-flash')]});
    if (!String(url).includes('/gemini-3.8-flash:')) return goodDraft();
    stalledSignal = opts.signal;
    if (!stallAtBody) return new Promise(() => {});
    return new Response(new ReadableStream({cancel() {streamCanceled = true;}}));
  };
  consent(); change('gemini-generate', 'click');
  await until(() => !get('gemini-result').hidden);
  assert.equal(stalledSignal.aborted, true);
  assert.equal(busy(), 'false');
}
assert.ok(streamCanceled);
assert.ok(budgets.length >= 4 && budgets.every(delay => delay <= 30000));

// A later discovery timeout must not prevent use of eligible models already returned.
let laterPageSignal;
globalThis.fetch = async (url, opts) => {
  if (opts.body) {
    assert.match(String(url), /gemini-3\.1-pro-preview:generateContent$/);
    assert.deepEqual(JSON.parse(opts.body).generationConfig.thinkingConfig, {thinkingLevel: 'low'});
    return goodDraft();
  }
  if (new URL(url).searchParams.has('pageToken')) {
    laterPageSignal = opts.signal;
    return new Promise(() => {});
  }
  return Response.json({models: [catalogModel('gemini-3.1-pro-preview')], nextPageToken: 'fixture-second-page'});
};
consent(); change('gemini-generate', 'click');
await until(() => !get('gemini-result').hidden);
assert.ok(laterPageSignal.aborted);
assert.equal(busy(), 'false');
globalThis.setTimeout = originalTimer;

// Simulate the total deadline without waiting or making a real Gemini request.
let usedDeadline;
globalThis.setTimeout = (fn, delay, ...args) => {
  if (delay === 90000) { usedDeadline = delay; return originalTimer(fn, 0, ...args); }
  return originalTimer(fn, delay, ...args);
};
globalThis.fetch = async (url, opts) => new Promise((resolve, reject) => {
  assert.equal(opts.headers['x-goog-api-key'], 'fixture-only');
  opts.signal.addEventListener('abort', () => reject(opts.signal.reason), {once: true});
});
consent(); change('gemini-generate', 'click');
await until(() => /too long|timed out/.test(get('gemini-status').textContent));
assert.equal(usedDeadline, 90000);
assert.equal(busy(), 'false');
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
  [{candidates: [{finishReason: 'STOP', content: {parts: [{text: 'a'.repeat(32001)}]}}]}, /complete draft/],
  [{candidates: [{finishReason: 'STOP', content: {parts: [{text: 'Small draft'}]}}],
    unrelated: 'a'.repeat(256 * 1024)}, /complete draft/],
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
