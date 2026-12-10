const API = 'https://api.github.com';
const UPSTREAM = 'alexandrepezzini/ai-job-radar-template';
const FILES = ['user_profile.json', 'sanitized_resume.md'];
const SHA = /^[a-f0-9]{40}$/i;

export function repositoryName(value) {
  const name = value.trim();
  if (!/^[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?\/[a-z0-9_.-]{1,100}$/i.test(name) ||
      ['.', '..'].includes(name.split('/')[1]) || name.toLowerCase() === UPSTREAM) {
    throw new Error('invalidRepo');
  }
  return name;
}

export async function api(path, credential, method = 'GET', body, expected = [200], readJson = true) {
  const url = new URL(path, API);
  if (url.origin !== API || !url.pathname.startsWith('/repos/') || url.username || url.password) {
    throw new Error('githubRequest');
  }
  const response = await fetch(url, {
    method, redirect: 'error', credentials: 'omit', cache: 'no-store', referrerPolicy: 'no-referrer',
    signal: AbortSignal.timeout(10_000),
    headers: {
      Accept: 'application/vnd.github+json', Authorization: `Bearer ${credential}`,
      'X-GitHub-Api-Version': '2022-11-28', ...(body ? {'Content-Type': 'application/json'} : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!expected.includes(response.status)) throw new Error('githubRequest');
  return readJson ? response.json() : undefined;
}

export async function verifyRepository(value, credential) {
  const name = repositoryName(value);
  const data = await api(`/repos/${name}`, credential);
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

export async function publishProfile(target, credential, profile, resume) {
  async function reverify() {
    const current = await verifyRepository(target.name, credential);
    if (current.id !== target.id || current.branch !== target.branch) throw new Error('targetChanged');
  }
  await reverify();
  const git = `/repos/${repositoryName(target.name)}/git`;
  const branch = target.branch.split('/').map(encodeURIComponent).join('/');
  async function readHead() {
    const data = await api(`${git}/ref/heads/${branch}`, credential);
    if (data?.ref !== `refs/heads/${target.branch}` || data?.object?.type !== 'commit') {
      throw new Error('githubRequest');
    }
    return sha(data.object.sha);
  }
  const head = await readHead();
  const parent = await api(`${git}/commits/${head}`, credential);
  if (sha(parent?.sha) !== head) throw new Error('githubRequest');
  const tree = sha(parent?.tree?.sha);
  await reverify();
  if (await readHead() !== head) throw new Error('targetChanged');
  const update = FILES.map((path, index) => ({
    path, mode: '100644', type: 'blob', content: index === 0 ? profile : resume,
  }));
  const created = await api(`${git}/trees`, credential, 'POST', {base_tree: tree, tree: update}, [201]);
  const commit = await api(`${git}/commits`, credential, 'POST', {
    message: 'Publish Job Radar profile', tree: sha(created?.sha), parents: [head],
  }, [201]);
  const next = sha(commit?.sha);
  await reverify();
  if (await readHead() !== head) throw new Error('targetChanged');
  const ref = await api(`${git}/refs/heads/${branch}`, credential, 'PATCH', {sha: next, force: false});
  if (ref?.ref !== `refs/heads/${target.branch}` || ref?.object?.type !== 'commit' ||
      sha(ref.object.sha) !== next || await readHead() !== next) throw new Error('githubRequest');
  return next;
}
