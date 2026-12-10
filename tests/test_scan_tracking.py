"""Synthetic, offline tests for GitHub's exact first-scan dispatch and tracking."""

import shutil
# Execute only Node, with static test scripts and no shell.
import subprocess  # nosec B404
import unittest
from pathlib import Path

NODE = shutil.which("node")
ROOT = Path(__file__).resolve().parents[1]
JS = """
import assert from 'node:assert/strict';
const target = {name: 'example-user/private-radar', id: 123, branch: 'radar/setup', commit: 'a'.repeat(40)};
const credential = 'synthetic-credential';
const runId = 987;
const repo = `/repos/${target.name}`;
const dispatch = `${repo}/actions/workflows/job_monitor.yml/dispatches`;
const check = `${repo}/actions/runs/${runId}`;
const calls = [];
const json = (payload, status = 200) => Response.json(payload, {status});
function stub(handler) {
  globalThis.fetch = async (url, options) => {
    assert.equal(url.origin, 'https://api.github.com');
    assert.equal(url.search, '');
    assert.equal(options.redirect, 'error');
    assert.equal(options.credentials, 'omit');
    assert.equal(options.cache, 'no-store');
    assert.equal(options.referrerPolicy, 'no-referrer');
    assert.equal(new Headers(options.headers).get('authorization'), `Bearer ${credential}`);
    calls.push([options.method, url.pathname]);
    return handler(url.pathname, options);
  };
}
const repository = {id: target.id, full_name: target.name, private: true};
const run = {id: runId, repository, head_branch: target.branch, head_sha: target.commit,
  path: '.github/workflows/job_monitor.yml@refs/heads/radar/setup', event: 'workflow_dispatch',
  status: 'completed', conclusion: 'success', url: 'https://untrusted.invalid/run'};
"""


@unittest.skipUnless(NODE, "Node.js is required for JavaScript transport tests")
class ScanTrackingTests(unittest.TestCase):
    def run_js(self, script: str) -> None:
        if NODE is None:
            self.skipTest("Node.js is required for JavaScript transport tests")
        # Static test input and the resolved Node executable, without a shell.
        result = subprocess.run(  # nosec B603  # noqa: S603
            [NODE, "--input-type=module", "-"],
            input=JS + script, text=True, capture_output=True, cwd=ROOT, timeout=10, check=False,
        )
        self.assertEqual(result.returncode, 0, f"{result.stdout}\n{result.stderr}")

    def test_dispatch_returns_only_positive_safe_integer_or_null(self) -> None:
        self.run_js("""
import {dispatchFirstScan} from './docs/github-provisioning.mjs';
const ref = `refs/heads/${target.branch}`;
let dispatched = json({workflow_run_id: runId, run_url: 'https://untrusted.invalid/run'});
let privateRepo = true;
let sha = target.commit;
const head = `${repo}/git/ref/heads/${target.branch}`;
stub((path, options) => {
  if (path === repo) return json({
    ...repository, private: privateRepo, visibility: 'private', default_branch: target.branch,
  });
  if (path === head) return json({ref, object: {type: 'commit', sha}});
  assert.equal(path, dispatch);
  assert.equal(options.method, 'POST');
  assert.equal(new Headers(options.headers).get('x-github-api-version'), '2026-03-10');
  assert.deepEqual(JSON.parse(options.body), {ref: target.branch});
  return dispatched;
});
assert.equal(await dispatchFirstScan(target, credential), runId);
assert.deepEqual(calls.splice(0), [['GET', repo], ['GET', head], ['POST', dispatch]]);
dispatched = new Response(null, {status: 204});
assert.equal(await dispatchFirstScan(target, credential), null);
assert.equal(calls.splice(0).filter(([method]) => method === 'POST').length, 1);
for (const value of ['987', 0, -1, 1.5, Number.MAX_SAFE_INTEGER + 1, undefined]) {
  dispatched = json({workflow_run_id: value});
  await assert.rejects(dispatchFirstScan(target, credential));
  assert.equal(calls.splice(0).filter(([method]) => method === 'POST').length, 1);
}
dispatched = new Response('{not json');
await assert.rejects(dispatchFirstScan(target, credential));
assert.equal(calls.splice(0).filter(([method]) => method === 'POST').length, 1);
privateRepo = false;
await assert.rejects(dispatchFirstScan(target, credential), /privateRequired/);
assert.deepEqual(calls.splice(0), [['GET', repo]]);
privateRepo = true;
sha = 'b'.repeat(40);
await assert.rejects(dispatchFirstScan(target, credential), /targetChanged/);
assert.deepEqual(calls.splice(0), [['GET', repo], ['GET', `${repo}/git/ref/heads/${target.branch}`]]);
""")

    def test_tracks_exact_run_with_ten_second_cadence(self) -> None:
        self.run_js("""
import {mock} from 'node:test';
import {trackFirstScan} from './docs/github-scan-tracking.mjs';
mock.timers.enable({apis: ['setTimeout']});
const tick = () => new Promise(resolve => setImmediate(resolve));
const states = [];
const queued = {...run, status: 'queued', conclusion: null};
const replies = [new Response(null, {status: 404}), json(queued), json(queued),
  json({...run, status: 'in_progress', conclusion: null}), json(run)];
stub((path, options) => {
  assert.equal(path, check);
  assert.equal(options.method, 'GET');
  return replies.shift();
});
const done = trackFirstScan(target, credential, runId, {onStatus: state => states.push(state)});
await tick();
assert.equal(calls.length, 1);
assert.deepEqual(states, []);
mock.timers.tick(9_999);
await tick();
assert.equal(calls.length, 1);
mock.timers.tick(1);
await tick();
assert.deepEqual(states, ['queued']);
for (let time = 0; time < 3; time++) {
  mock.timers.tick(10_000);
  await tick();
}
await done;
assert.equal(calls.length, 5);
assert.deepEqual(states, ['queued', 'inProgress', 'success']);
mock.timers.tick(180_000);
assert.equal(calls.length, 5);
""")

    def test_rejects_mismatched_runs_and_only_reports_verified_outcomes(self) -> None:
        self.run_js("""
import {trackFirstScan} from './docs/github-scan-tracking.mjs';
const statuses = async id => {
  const states = [];
  await trackFirstScan(target, credential, id, {onStatus: state => states.push(state)});
  return states;
};
for (const mismatch of [{id: 988}, {head_branch: 'other'}, {head_sha: 'b'.repeat(40)},
  {repository: {...repository, id: 42}}, {repository: {...repository, full_name: 'example-user/other'}},
  {repository: {...repository, private: false}}, {event: 'schedule'},
  {path: '.github/workflows/another.yml'}, {path: '.github/workflows/job_monitor.yml@other'},
  {status: 'unfamiliar'}, {conclusion: null}]) {
  stub(() => json({...run, ...mismatch}));
  assert.deepEqual(await statuses(runId), ['unavailable']);
}
for (const [conclusion, status] of [['success', 'success'], ['failure', 'failed'], ['cancelled', 'failed']]) {
  stub(() => json({...run, path: '.github/workflows/job_monitor.yml', conclusion}));
  assert.deepEqual(await statuses(runId), [status]);
}
for (const response of [new Response(null, {status: 403}), new Response('not json')]) {
  stub(() => response);
  assert.deepEqual(await statuses(runId), ['unavailable']);
}
calls.length = 0;
for (const id of [null, '987', -1, Number.MAX_SAFE_INTEGER + 1]) {
  assert.deepEqual(await statuses(id), ['unavailable']);
}
assert.deepEqual(calls, []);
""")

    def test_cancellation_and_deadline_abort_active_work(self) -> None:
        self.run_js("""
import {mock} from 'node:test';
import {trackFirstScan} from './docs/github-scan-tracking.mjs';
mock.timers.enable({apis: ['setTimeout']});
const tick = () => new Promise(resolve => setImmediate(resolve));
const states = [];
const onStatus = state => states.push(state);
const caller = new AbortController();
stub(() => json({...run, status: 'in_progress', conclusion: null}));
const first = trackFirstScan(target, credential, runId, {signal: caller.signal, onStatus});
await tick();
caller.abort();
await first;
await trackFirstScan(target, credential, runId, {signal: caller.signal, onStatus});
mock.timers.tick(180_000);
assert.equal(calls.length, 1);
assert.deepEqual(states.splice(0), ['inProgress']);
let active;
stub((_, options) => {
  active = options.signal;
  return new Promise((resolve, reject) => {
    active.addEventListener('abort', () => reject(active.reason), {once: true});
  });
});
const inFlight = new AbortController();
const second = trackFirstScan(target, credential, runId, {signal: inFlight.signal, onStatus});
inFlight.abort();
await second;
assert.equal(active.aborted, true);
assert.deepEqual(states, []);
const third = trackFirstScan(target, credential, runId, {onStatus});
mock.timers.tick(179_999);
assert.equal(active.aborted, false);
mock.timers.tick(1);
await third;
assert.equal(active.aborted, true);
assert.deepEqual(states, ['unavailable']);
assert.equal(calls.length, 3);
""")
