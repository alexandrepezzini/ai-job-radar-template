import { api, repositoryName, verifyRepository } from './github-publication.mjs';
import { sealSecret } from './seal-secret.mjs';

async function checkPublication(target, credential) {
  const name = repositoryName(target.name);
  const verified = await verifyRepository(name, credential);
  if (verified.id !== target.id || verified.branch !== target.branch ||
      typeof target.commit !== 'string' || !/^[a-f0-9]{40}$/i.test(target.commit)) throw new Error('targetChanged');
  const branch = verified.branch.split('/').map(encodeURIComponent).join('/');
  const ref = await api(`/repos/${name}/git/ref/heads/${branch}`, credential);
  if (ref?.ref !== `refs/heads/${verified.branch}` || ref?.object?.type !== 'commit' ||
      ref.object.sha !== target.commit) throw new Error('targetChanged');
  return `/repos/${name}/actions`;
}

export async function saveNotificationSecrets(target, credential, channel, identifier, secret) {
  if (typeof identifier !== 'string' || !identifier.trim() || identifier.length > 512 ||
      typeof secret !== 'string' || !secret.trim() || secret.length > 512) throw new Error('invalidCredentials');
  const entries = channel === 'telegram' ? [['TELEGRAM_TOKEN', identifier], ['TELEGRAM_CHAT_ID', secret]] :
    channel === 'email' ? [['GMAIL_USER', identifier], ['GMAIL_APP_PASSWORD', secret.replace(/\s/g, '')]] : null;
  if (!entries) throw new Error('invalidCredentials');
  const base = await checkPublication(target, credential);
  const payload = await api(`${base}/secrets/public-key`, credential);
  if (typeof payload?.key_id !== 'string' || !payload.key_id || payload.key_id.length > 256 ||
      typeof payload.key !== 'string') throw new Error('githubRequest');
  const encrypted = await Promise.all(entries.map(async ([name, value]) => ({
    name, body: {encrypted_value: await sealSecret(value, payload.key), key_id: payload.key_id},
  })));
  await checkPublication(target, credential);
  const failures = [];
  for (const {name, body} of encrypted) {
    try { await api(`${base}/secrets/${name}`, credential, 'PUT', body, [201, 204], false); }
    catch { failures.push(name); }
  }
  return {saved: failures.length === 0, failures};
}

export async function dispatchFirstScan(target, credential) {
  const base = await checkPublication(target, credential);
  await api(`${base}/workflows/job_monitor.yml/dispatches`, credential, 'POST', {ref: target.branch}, [200, 204], false);
}
