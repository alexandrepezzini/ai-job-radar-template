import { api, publishNotificationChannel, repositoryName, verifyRepository } from './github-publication.mjs';
import { requestFirstScan } from './github-scan-tracking.mjs';
import { sealSecret } from './seal-secret.mjs';

async function checkPublication(target, credential, signal) {
  const name = repositoryName(target.name);
  const verified = await verifyRepository(name, credential, signal);
  if (verified.id !== target.id || verified.branch !== target.branch ||
      typeof target.commit !== 'string' || !/^[a-f0-9]{40}$/i.test(target.commit)) throw new Error('targetChanged');
  const branch = verified.branch.split('/').map(encodeURIComponent).join('/');
  const ref = await api(`/repos/${name}/git/ref/heads/${branch}`, credential, 'GET', undefined, [200], true, signal);
  if (ref?.ref !== `refs/heads/${verified.branch}` || ref?.object?.type !== 'commit' ||
      ref.object.sha !== target.commit) throw new Error('targetChanged');
  return `/repos/${name}/actions`;
}

// The GitHub secrets API cannot transact with Git refs. Seal and save all selected
// secrets first, and commit only after each write is confirmed. Never roll back or
// read back secrets; failed saves can be retried explicitly after checking GitHub.
export async function saveNotificationSecrets(published, credential, channel, identifier, secret, geminiKey = null, signal) {
  const {target, profile} = published;
  if (!['none', 'telegram', 'email'].includes(channel)) throw new Error('invalidCredentials');
  const changed = channel !== published.channel;
  let nextProfile = profile;
  if (changed) {
    const canonical = JSON.parse(profile);
    if (canonical?.notification_channel !== published.channel) throw new Error('targetChanged');
    nextProfile = `${JSON.stringify({...canonical, notification_channel: channel}, null, 2)}\n`;
  }
  if (channel !== 'none' && (typeof identifier !== 'string' || !identifier.trim() || identifier.length > 512 ||
      typeof secret !== 'string' || !secret.trim() || secret.length > 512)) throw new Error('invalidCredentials');
  const entries = channel === 'telegram' ? [['TELEGRAM_TOKEN', identifier], ['TELEGRAM_CHAT_ID', secret]] :
    channel === 'email' ? [['GMAIL_USER', identifier], ['GMAIL_APP_PASSWORD', secret.replace(/\s/g, '')]] : [];
  if (channel === 'none' && geminiKey === null && !changed) throw new Error('invalidCredentials');
  if (geminiKey !== null) {
    if (typeof geminiKey !== 'string' || !geminiKey || geminiKey.length > 512 || /\s/u.test(geminiKey)) {
      throw new Error('invalidCredentials');
    }
    entries.push(['GEMINI_API_KEY', geminiKey]);
  }
  const base = await checkPublication(target, credential, signal);
  if (entries.length) {
    const payload = await api(`${base}/secrets/public-key`, credential, 'GET', undefined, [200], true, signal);
    if (typeof payload?.key_id !== 'string' || !payload.key_id || payload.key_id.length > 256 ||
        typeof payload.key !== 'string') throw new Error('githubRequest');
    const encrypted = await Promise.all(entries.map(async ([name, value]) => ({
      name, body: {encrypted_value: await sealSecret(value, payload.key), key_id: payload.key_id},
    })));
    for (const {name, body} of encrypted) {
      await checkPublication(target, credential, signal);
      await api(`${base}/secrets/${name}`, credential, 'PUT', body, [201, 204], false, signal);
    }
  }
  const commit = changed ? await publishNotificationChannel(target, credential, nextProfile, signal) : target.commit;
  return {target: {...target, commit}, channel, profile: nextProfile};
}

export async function dispatchFirstScan(target, credential, signal) {
  const checked = {...target};
  await checkPublication(checked, credential, signal);
  return requestFirstScan(checked, credential, signal);
}
