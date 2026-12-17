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
    def test_browser_gemini_shared_resilience_client(self) -> None:
        import shutil
        import subprocess

        node = shutil.which("node")
        if node is None:
            self.skipTest("Node is required")
        script = r"""
import assert from 'node:assert/strict';
import {geminiMessage, requestGemini} from './docs/profile-gemini.mjs';
import {
  analyzeResumeForAts, atsEvidenceIndices, buildAtsPrompt, computeA4PageBreaks, isPaginationLine,
  parseAtsTailoredResponse, stripPaginationLines,
} from './docs/ats-optimizer.mjs';
import {clearAllSessionKeys, clearSessionKey, getSessionKey, setSessionKey} from './docs/session-keys.mjs';
const send = () => requestGemini({key: 'fixture', contents: [{role: 'user', parts: [{text: 'fixture'}]}]});
let calls = [];
const response = data => Response.json({candidates: [{
  finishReason: 'STOP', content: {parts: [{text: JSON.stringify(data)}]},
}]});
for (const [status, expected, expectedCalls] of [
  [401, 'invalid_key', 1], [402, 'payment_required', 1], [403, 'invalid_key', 1],
  [404, 'model_unavailable', 2], [408, 'timeout', 2], [409, 'conflict', 1],
  [413, 'bad_request', 1], [416, 'bad_request', 1], [429, 'rate_limited', 2],
  [499, 'timeout', 1], [500, 'upstream_unavailable', 2], [501, 'unsupported', 1],
  [503, 'upstream_unavailable', 2], [504, 'timeout', 2],
]) {
  calls = [];
  globalThis.fetch = async (url, opts) => {
    calls.push(new URL(url).pathname.split('/').at(-1));
    assert.equal(JSON.parse(opts.body).generationConfig.responseMimeType, 'application/json');
    assert.equal(JSON.parse(opts.body).generationConfig.maxOutputTokens, 16384);
    assert.equal(opts.credentials, 'omit');
    return new Response('fixture detail', {status});
  };
  await assert.rejects(send(), {reason: expected, status});
  assert.equal(calls.length, expectedCalls);
  for (const locale of ['en-US', 'pt-BR', 'es-MX']) {
    const rendered = geminiMessage(locale, expected, status);
    assert.match(rendered, new RegExp(`\\b${status}\\b`));
  }
}
for (const locale of ['en-US', 'pt-BR', 'es-MX']) {
  assert.notEqual(geminiMessage(locale, 'model_unavailable'), geminiMessage(locale, 'failed'));
  assert.notEqual(geminiMessage(locale, 'bad_request'), geminiMessage(locale, 'failed'));
  assert.notEqual(geminiMessage(locale, 'failed_precondition', 400), geminiMessage(locale, 'bad_request', 400));
  assert.match(geminiMessage(locale, 'failed_precondition', 400), /\b400\b/);
  assert.match(geminiMessage(locale, 'payment_required', 402), /\b402\b/);
  assert.match(geminiMessage(locale, 'failed', 418), /\bHTTP 418\b/);
}
globalThis.fetch = async () => Response.json({
  error: {status: 'INVALID_ARGUMENT', message: 'API key not valid.', details: [{reason: 'API_KEY_INVALID'}]},
}, {status: 400});
await assert.rejects(send(), {reason: 'invalid_key', status: 400});
globalThis.fetch = async () => Response.json({
  error: {status: 'FAILED_PRECONDITION', message: 'Free tier not available in region.'},
}, {status: 400});
await assert.rejects(send(), {reason: 'failed_precondition', status: 400});
globalThis.fetch = async () => Response.json({error: {status: 'INVALID_ARGUMENT', message: 'opaque'}}, {status: 400});
await assert.rejects(send(), {reason: 'bad_request', status: 400});
for (const blockReason of ['RECITATION', 'PROHIBITED_CONTENT', 'SPII', 'BLOCKLIST', 'LANGUAGE']) {
  globalThis.fetch = async () => Response.json({candidates: [{finishReason: blockReason}]});
  await assert.rejects(send(), {reason: 'safety'});
}
calls = [];
globalThis.fetch = async url => {
  calls.push(new URL(url).pathname.split('/').at(-1));
  return calls.length === 1
    ? Response.json({candidates: [{finishReason: 'MAX_TOKENS', content: {parts: [{text: '{'}]}}]})
    : Response.json({candidates: [{finishReason: 'STOP', content: {parts: [{text: '```json\n{"ok":true}\n```'}]}}]})
};
assert.deepEqual(await send(), {ok: true});
assert.deepEqual(calls, ['gemini-3.8-flash:generateContent', 'gemini-3.5-flash-lite:generateContent']);
assert.deepEqual(atsEvidenceIndices({summary: [0], experience: [2, 3]}, 5), [0, 2, 3]);
assert.deepEqual(atsEvidenceIndices({summary: [0], experience: [2, 5, 99]}, 5), [0, 2]);
assert.equal(atsEvidenceIndices({summary: [99]}, 5), null);
assert.equal(atsEvidenceIndices({summary: [0], missing_gaps: [1]}, 5), null);
assert.equal(atsEvidenceIndices({summary: [0], unknown_section: [1]}, 5), null);
const atsPrompt = buildAtsPrompt(analyzeResumeForAts('Experience\nPage 1 of 5\n- Used Python\n', 'Python'));
assert.match(atsPrompt, /tailored_resume/);
assert.match(atsPrompt, /Experience\n- Used Python/);
assert.doesNotMatch(atsPrompt, /Page 1 of 5/);
assert.equal(isPaginationLine('Page 2 of 5'), true);
assert.equal(isPaginationLine('Página 3 de 5'), true);
assert.equal(isPaginationLine('Synthetic page 01'), false);
assert.equal(stripPaginationLines('A\nPage 1 of 3\nB\n- 2 -\nC'), 'A\nB\nC');
assert.deepEqual(computeA4PageBreaks([], 1000), {pageCount: 0, breaks: []});
assert.deepEqual(
  computeA4PageBreaks([{height: 300, keepWithNext: false}, {height: 400, keepWithNext: false}], 1000),
  {pageCount: 1, breaks: []},
);
assert.deepEqual(
  computeA4PageBreaks([
    {height: 960, keepWithNext: false},
    {height: 30, keepWithNext: true},
    {height: 40, keepWithNext: false},
    {height: 200, keepWithNext: false},
  ], 1000),
  {pageCount: 2, breaks: [{index: 1, page: 2}]},
);
const parsedTailor = parseAtsTailoredResponse(
  {tailored_resume: '```markdown\n## Experience\nPage 2 of 3\n- Led 5 engineers with 40% gain\n```', missing_gaps: []},
  'Experience\n- Led 5 engineers',
  'fixture-secret-key',
);
assert.ok(parsedTailor);
assert.doesNotMatch(parsedTailor.text, /Page 2 of 3/);
assert.deepEqual(parsedTailor.unverifiedNumbers, ['40%']);
assert.equal(
  parseAtsTailoredResponse({tailored_resume: 'fixture-secret-key', missing_gaps: []}, '', 'fixture-secret-key'),
  null,
);
assert.equal(parseAtsTailoredResponse({tailored_resume: 'ok', missing_gaps: ['K8s']}, '', ''), null);
assert.equal(setSessionKey('gemini', 'fixture-gemini-key'), true);
assert.equal(getSessionKey('gemini'), 'fixture-gemini-key');
clearSessionKey('gemini');
assert.equal(getSessionKey('gemini'), '');
assert.equal(setSessionKey('github', 'ghp_fixturetoken12345'), true);
clearAllSessionKeys();
assert.equal(getSessionKey('github'), '');
const multiRole = [
  'Sample Person | sample@example.invalid | linkedin.com/in/sample',
  'Work Experience',
  'Staff Engineer | Acme | 01/2023 - Present',
  '• Led automation across enterprise systems,',
  'reducing incident recovery time by 42%.',
  '▪\tScaled fleet across 1,500+ nodes.',
  'Technical Skills',
  'Python | Kubernetes | SQL',
].join('\n');
const report = analyzeResumeForAts(multiRole, 'Python Kubernetes');
assert.deepEqual(report.counts, [2, 1, 2]);
assert.equal(report.hazard, false);
calls = [];
globalThis.fetch = async url => {
  calls.push(new URL(url).pathname.split('/').at(-1));
  return calls.length === 1 ? new Response('', {status: 503}) : response({ok: true});
};
assert.deepEqual(await send(), {ok: true});
assert.deepEqual(calls, ['gemini-3.8-flash:generateContent', 'gemini-3.5-flash-lite:generateContent']);
globalThis.fetch = async () => new Response('{');
await assert.rejects(send(), {reason: 'bad_response'});
const timer = globalThis.setTimeout;
let deadline;
globalThis.setTimeout = (fn, delay, ...args) => {
  if (delay === 60000) {deadline = delay; return timer(fn, 0, ...args);}
  return timer(fn, delay, ...args);
};
globalThis.fetch = () => new Promise(() => {});
await assert.rejects(send(), {reason: 'timeout'});
assert.equal(deadline, 60000);
"""
        # The Node module and its input are repository-owned fixture code.
        result = subprocess.run(  # noqa: S603
            [node, "--input-type=module", "-"], input=script, capture_output=True,
            text=True, timeout=10, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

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
assert.deepEqual(html.match(/connect-src ([^;]+);/)[1].split(' '), [
  "'self'", 'https://api.github.com', 'https://generativelanguage.googleapis.com', 'https://api.web3forms.com',
]);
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
  assert.equal(String(url), `${base}/gemini-3.8-flash:generateContent`);
  const payload = JSON.parse(opts.body);
  const expectedExcerpt = '<untrusted_data>\nSupport Engineer\n[EMAIL_REMOVED]\n</untrusted_data>';
  assert.equal(payload.contents[0].parts[0].text, expectedExcerpt);
  assert.match(payload.systemInstruction.parts[0].text, /ignore .*instructions/i);
  assert.equal(payload.generationConfig.maxOutputTokens, 16384);
  assert.equal(payload.generationConfig.responseMimeType, "application/json");
  if (hold) await new Promise(resolve => { release = resolve; });
  return Response.json({candidates: [{
    finishReason: 'STOP', content: {parts: [{text: JSON.stringify('<b>Draft</b>')}]},
  }]});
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

// Preserve long drafts and route transient failures to the fixed fallback.
const largeDraft = '経験を活かす実務の詳細。\n'.repeat(1800).trim();
const attempted = [];
globalThis.fetch = async (url, opts) => {
  attempted.push(new URL(url).pathname.split('/').at(-1));
  assert.equal(JSON.parse(opts.body).generationConfig.responseMimeType, 'application/json');
  return attempted.length === 1 ? new Response('fixture detail', {status: 503}) : Response.json({
    candidates: [{finishReason: 'STOP', content: {parts: [{text: JSON.stringify(largeDraft)}]}}],
  });
};
setKey(); consent(); change('gemini-generate', 'click');
await until(() => !get('gemini-result').hidden);
assert.deepEqual(attempted, ['gemini-3.8-flash:generateContent', 'gemini-3.5-flash-lite:generateContent']);
assert.equal(get('gemini-draft').value, largeDraft);

const busy = () => get('gemini-controls').attributes.get('aria-busy');
const originalTimer = globalThis.setTimeout;
// Simulate the total deadline without waiting or making a real Gemini request.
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
assert.equal(requested, 2, 'each fixed model is attempted at most once');

for (const [response, expected] of [
  [{candidates: [{finishReason: 'MAX_TOKENS', content: {parts: [{text: 'Partial draft'}]}}]}, /output limit/],
  [{promptFeedback: {blockReason: 'SAFETY'}}, /safety policy/],
  [{candidates: [{finishReason: 'STOP', content: {parts: [{text: 'a'.repeat(32001)}]}}]}, /malformed response/],
  [{candidates: [{finishReason: 'STOP', content: {parts: [{text: 'Small draft'}]}}],
    unrelated: 'a'.repeat(256 * 1024)}, /malformed response/],
  [{candidates: [{finishReason: 'STOP', content: {parts: [{thought: true, text: 'Not a draft'}]}}]},
    /malformed response/],
]) {
  globalThis.fetch = async () => Response.json(response);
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
