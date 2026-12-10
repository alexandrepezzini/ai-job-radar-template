const API = 'https://api.github.com';
const UPSTREAM = 'alexandrepezzini/ai-job-radar-template';
const FILES = ['user_profile.json', 'sanitized_resume.md'];
const SHA = /^[a-f0-9]{40}$/i;

export function repositoryName(value) {
  const input = value.trim();
  const url = /^https:\/\/github\.com\/([^/]+\/[^/]+)\/?$/i.exec(input);
  const name = url ? url[1].replace(/\.git$/i, '') : input;
  if (!/^[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?\/[a-z0-9_.-]{1,100}$/i.test(name) ||
      ['.', '..'].includes(name.split('/')[1]) || name.toLowerCase() === UPSTREAM) {
    throw new Error('invalidRepo');
  }
  return name;
}

export async function api(path, credential, method = 'GET', body, expected = [200], readJson = true, signal) {
  signal?.throwIfAborted();
  const url = new URL(path, API);
  if (url.origin !== API || !url.pathname.startsWith('/repos/') || url.username || url.password) {
    throw new Error('githubRequest');
  }
  const response = await fetch(url, {
    method, redirect: 'error', credentials: 'omit', cache: 'no-store', referrerPolicy: 'no-referrer',
    signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(10_000)]) : AbortSignal.timeout(10_000),
    headers: {
      Accept: 'application/vnd.github+json', Authorization: `Bearer ${credential}`,
      'X-GitHub-Api-Version': '2022-11-28', ...(body ? {'Content-Type': 'application/json'} : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  signal?.throwIfAborted();
  if (!expected.includes(response.status)) throw new Error('githubRequest');
  return readJson ? response.json() : undefined;
}

export async function verifyRepository(value, credential, signal) {
  const name = repositoryName(value);
  const data = await api(`/repos/${name}`, credential, 'GET', undefined, [200], true, signal);
  const branch = data?.default_branch;
  if (data?.private !== true || data?.visibility !== 'private' ||
      typeof data.full_name !== 'string' || data.full_name.toLowerCase() !== name.toLowerCase() ||
      !Number.isSafeInteger(data.id) || data.id <= 0 ||
      typeof branch !== 'string' || !branch || branch.length > 255 ||
      branch.split('/').some(part => !part || part.startsWith('.') || part.endsWith('.') || part.endsWith('.lock')) ||
      /[\s~^:?*\[\\]|\.\.|@\{/u.test(branch)) throw new Error('privateRequired');
  return {name, branch, id: data.id};
}

function sha(value) {
  if (typeof value !== 'string' || !SHA.test(value)) throw new Error('githubRequest');
  return value;
}

const WORKFLOW = '.github/workflows/job_monitor.yml';
const CRONS = new Map([
  ['1x', '17 12 * * *'], ['2x', '17 12,22 * * *'], ['4x', '17 0,6,12,18 * * *'], ['12x', '17 */2 * * *'],
]);

// Only rewrite a single, simple schedule entry under the template's top-level `on`.
// Refuse custom YAML shapes instead of reserializing or guessing at their meaning.
export function updateJobCron(source, frequency) {
  const cron = CRONS.get(frequency);
  const triggers = [...source.matchAll(/^on:[ \t]*(?:#[^\r\n]*)?\r?\n((?: +[^\r\n]*\r?\n|\r?\n)*)/gm)];
  if (!cron || triggers.length !== 1) throw new Error('scheduleUnavailable');
  const [block, content] = triggers[0];
  const schedules = [...content.matchAll(/^  schedule:[ \t]*(?:#[^\r\n]*)?\r?\n((?: {3,}[^\r\n]*\r?\n|\r?\n)*)/gm)];
  if (schedules.length !== 1) throw new Error('scheduleUnavailable');
  const [schedule, body] = schedules[0];
  const match = /^( *- cron: *)(['"])([^'"\r\n]+)\2([ \t]*(?:#[^\r\n]*)?)(\r?\n)(\s*)$/.exec(body);
  if (!match) throw new Error('scheduleUnavailable');
  const replaced = schedule.slice(0, -body.length) + `${match[1]}${match[2]}${cron}${match[2]}${match[4]}${match[5]}${match[6]}`;
  const start = triggers[0].index;
  return source.slice(0, start) + block.replace(schedule, () => replaced) + source.slice(start + block.length);
}

// Stage only the canonical profile at the exact published parent. A preflight HEAD
// check plus a non-force ref update rejects ordinary concurrent branch advances.
export async function publishNotificationChannel(target, credential, profile, signal) {
  const git = `/repos/${repositoryName(target.name)}/git`;
  const branch = target.branch.split('/').map(encodeURIComponent).join('/');
  const request = (path, method, body, expected) => api(path, credential, method, body, expected, true, signal);
  async function checkHead(expected) {
    const current = await verifyRepository(target.name, credential, signal);
    if (current.id !== target.id || current.branch !== target.branch) throw new Error('targetChanged');
    const ref = await request(`${git}/ref/heads/${branch}`);
    if (!matchesRef(ref, target.branch, expected)) throw new Error('targetChanged');
  }
  const head = sha(target.commit);
  await checkHead(head);
  const parent = await request(`${git}/commits/${head}`);
  if (sha(parent?.sha) !== head) throw new Error('githubRequest');
  const tree = sha(parent?.tree?.sha);
  await checkHead(head);
  const created = await request(`${git}/trees`, 'POST', {
    base_tree: tree, tree: [{path: FILES[0], mode: '100644', type: 'blob', content: profile}],
  }, [201]);
  await checkHead(head);
  const commit = await request(`${git}/commits`, 'POST', {
    message: 'Update Job Radar notification channel', tree: sha(created?.sha), parents: [head],
  }, [201]);
  const next = sha(commit?.sha);
  await checkHead(head);
  const ref = await request(`${git}/refs/heads/${branch}`, 'PATCH', {sha: next, force: false});
  if (!matchesRef(ref, target.branch, next)) throw new Error('githubRequest');
  await checkHead(next);
  return next;
}

function matchesRef(ref, branch, expected) {
  return ref?.ref === `refs/heads/${branch}` && ref?.object?.type === 'commit' && ref.object.sha === expected;
}

export async function publishProfile(target, credential, profile, resume, schedule = null, signal) {
  const request = (path, method, body, expected) => api(path, credential, method, body, expected, true, signal);
  async function reverify() {
    const current = await verifyRepository(target.name, credential, signal);
    if (current.id !== target.id || current.branch !== target.branch) throw new Error('targetChanged');
  }
  await reverify();
  const git = `/repos/${repositoryName(target.name)}/git`;
  const branch = target.branch.split('/').map(encodeURIComponent).join('/');
  async function readHead() {
    const data = await request(`${git}/ref/heads/${branch}`);
    if (data?.ref !== `refs/heads/${target.branch}` || data?.object?.type !== 'commit') {
      throw new Error('githubRequest');
    }
    return sha(data.object.sha);
  }
  const head = await readHead();
  const parent = await request(`${git}/commits/${head}`);
  if (sha(parent?.sha) !== head) throw new Error('githubRequest');
  const tree = sha(parent?.tree?.sha);
  await reverify();
  if (await readHead() !== head) throw new Error('targetChanged');
  const update = FILES.map((path, index) => ({
    path, mode: '100644', type: 'blob', content: index === 0 ? profile : resume,
  }));
  if (schedule !== null) {
    const path = `/repos/${repositoryName(target.name)}/contents/${WORKFLOW}?ref=${head}`;
    const file = await request(path);
    if (file?.type !== 'file' || file.path !== WORKFLOW || file.encoding !== 'base64' ||
        typeof file.content !== 'string' || file.content.length > 100_000) throw new Error('scheduleUnavailable');
    let source;
    try {
      source = new TextDecoder('utf-8', {fatal: true, ignoreBOM: true}).decode(
        Uint8Array.from(atob(file.content), character => character.charCodeAt(0)));
    } catch { throw new Error('scheduleUnavailable'); }
    const content = updateJobCron(source, schedule);
    if (source !== content) update.push({path: WORKFLOW, mode: '100644', type: 'blob', content});
    await reverify();
    if (await readHead() !== head) throw new Error('targetChanged');
  }
  const created = await request(`${git}/trees`, 'POST', {base_tree: tree, tree: update}, [201]);
  const commit = await request(`${git}/commits`, 'POST', {
    message: 'Publish Job Radar profile', tree: sha(created?.sha), parents: [head],
  }, [201]);
  const next = sha(commit?.sha);
  await reverify();
  if (await readHead() !== head) throw new Error('targetChanged');
  const ref = await request(`${git}/refs/heads/${branch}`, 'PATCH', {sha: next, force: false});
  if (ref?.ref !== `refs/heads/${target.branch}` || ref?.object?.type !== 'commit' ||
      sha(ref.object.sha) !== next || await readHead() !== next) throw new Error('githubRequest');
  return next;
}
