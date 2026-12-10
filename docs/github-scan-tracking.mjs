import { repositoryName } from './github-publication.mjs';

const API = 'https://api.github.com';
const WORKFLOW = 'job_monitor.yml';
const WORKFLOW_PATH = `.github/workflows/${WORKFLOW}`;
const POLL_INTERVAL = 10_000;
const MAX_TRACKING_TIME = 180_000;
const QUEUED = new Set(['queued', 'requested', 'waiting', 'pending']);
const NON_SUCCESS = new Set(['action_required', 'cancelled', 'failure', 'neutral', 'skipped', 'stale',
  'startup_failure', 'timed_out']);

const validId = value => Number.isSafeInteger(value) && value > 0;

// Only the two locally constructed Actions paths below receive the credential. Never use a
// response's run_url/html_url or follow a redirect. No run data or credential is persisted.
async function scanRequest(path, credential, signal, body) {
  signal?.throwIfAborted();
  const url = new URL(path, API);
  if (url.origin !== API || !url.pathname.startsWith('/repos/') || url.username || url.password) {
    throw new Error('githubRequest');
  }
  const requestSignal = AbortSignal.timeout(POLL_INTERVAL);
  return fetch(url, {
    method: body ? 'POST' : 'GET', redirect: 'error', credentials: 'omit', cache: 'no-store',
    referrerPolicy: 'no-referrer',
    signal: signal ? AbortSignal.any([signal, requestSignal]) : requestSignal,
    headers: {
      Accept: 'application/vnd.github+json', Authorization: `Bearer ${credential}`,
      'X-GitHub-Api-Version': '2026-03-10', ...(body ? {'Content-Type': 'application/json'} : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
}

// Called after provisioning revalidates the private repository and published branch HEAD.
export async function requestFirstScan(target, credential, signal) {
  const name = repositoryName(target.name);
  // The 2026-03-10 version supplies run details by default; do not retry an uncertain POST.
  const response = await scanRequest(`/repos/${name}/actions/workflows/${WORKFLOW}/dispatches`,
    credential, signal, {ref: target.branch});
  signal?.throwIfAborted();
  if (response.status === 204) return null;
  if (response.status !== 200) throw new Error('githubRequest');
  const data = await response.json().catch(() => { throw new Error('githubRequest'); });
  signal?.throwIfAborted();
  if (!validId(data?.workflow_run_id)) throw new Error('githubRequest');
  return data.workflow_run_id;
}

function runState(run, target, runId) {
  const repository = run?.repository;
  if (run?.id !== runId || repository?.id !== target.id || repository.private !== true ||
      typeof repository.full_name !== 'string' || repository.full_name.toLowerCase() !== target.name.toLowerCase() ||
      run.event !== 'workflow_dispatch' || run.head_branch !== target.branch || run.head_sha !== target.commit ||
      ![WORKFLOW_PATH, `${WORKFLOW_PATH}@${target.branch}`, `${WORKFLOW_PATH}@refs/heads/${target.branch}`].includes(run.path)) {
    return 'unavailable';
  }
  if (run.status === 'completed') {
    if (run.conclusion === 'success') return 'success';
    return NON_SUCCESS.has(run.conclusion) ? 'failed' : 'unavailable';
  }
  if (run.conclusion !== null) return 'unavailable';
  if (QUEUED.has(run.status)) return 'queued';
  return run.status === 'in_progress' ? 'inProgress' : 'unavailable';
}

function waitForNextCheck(signal) {
  return new Promise(resolve => {
    if (signal.aborted) { resolve(); return; }
    function done() {
      clearTimeout(timer);
      signal.removeEventListener('abort', done);
      resolve();
    }
    const timer = setTimeout(done, POLL_INTERVAL);
    signal.addEventListener('abort', done, {once: true});
  });
}

/**
 * Report only state changes from the exact dispatched run. Caller abort silently stops tracking;
 * timeout, invalid data and request failures report unavailable, not a workflow failure.
 */
export async function trackFirstScan(target, credential, runId, {signal, onStatus} = {}) {
  if (signal?.aborted) return;
  let tracked;
  try { tracked = {...target, name: repositoryName(target.name)}; }
  catch { onStatus?.('unavailable'); return; }
  if (!validId(runId) || !validId(tracked.id) || typeof tracked.branch !== 'string' || !tracked.branch ||
      typeof tracked.commit !== 'string' || !/^[a-f0-9]{40}$/i.test(tracked.commit)) {
    onStatus?.('unavailable');
    return;
  }
  const path = `/repos/${tracked.name}/actions/runs/${runId}`;
  const deadline = new AbortController();
  const trackingSignal = signal ? AbortSignal.any([signal, deadline.signal]) : deadline.signal;
  const timer = setTimeout(() => deadline.abort(), MAX_TRACKING_TIME);
  let previous;
  try {
    while (!trackingSignal.aborted) {
      let state = 'unavailable';
      try {
        const response = await scanRequest(path, credential, trackingSignal);
        if (response.status === 200) state = runState(await response.json(), tracked, runId);
        // A newly dispatched run may briefly not exist yet. Retry only the same GET.
        else if (response.status === 404 && previous === undefined) state = undefined;
      } catch { /* No request details or server response are exposed to the UI. */ }
      if (trackingSignal.aborted) break;
      if (state !== undefined && state !== previous) onStatus?.(state);
      if (state === 'success' || state === 'failed' || state === 'unavailable') return;
      previous = state;
      await waitForNextCheck(trackingSignal);
    }
    if (!signal?.aborted) onStatus?.('unavailable');
  } finally {
    clearTimeout(timer);
  }
}
