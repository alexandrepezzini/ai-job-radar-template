// Same-origin, same-tab session credential store.
// Uses sessionStorage only (never localStorage) with an in-memory fallback when storage is unavailable.
const PREFIX = 'ai-job-radar:session-key:';
const memory = new Map();

const validators = {
  gemini: value => value.length > 0 && value.length <= 512 && !/[\s\p{Cc}]/u.test(value),
  github: value => /^[\x21-\x7e]{1,512}$/.test(value),
  githubRepo: value => value.length > 0 && value.length <= 200 && !/[\p{Cc}]/u.test(value),
  telegramToken: value => value.length > 0 && value.length <= 512 && !/[\p{Cc}]/u.test(value),
  telegramChatId: value => value.length > 0 && value.length <= 128 && !/[\p{Cc}]/u.test(value),
  gmailUser: value => value.length > 0 && value.length <= 254 && !/[\p{Cc}]/u.test(value),
  gmailPassword: value => value.length > 0 && value.length <= 512 && !/[\p{Cc}]/u.test(value),
};

function storage() {
  try {
    return typeof sessionStorage !== 'undefined' ? sessionStorage : null;
  } catch {
    return null;
  }
}

export function getSessionKey(name) {
  if (!Object.hasOwn(validators, name)) return '';
  const store = storage();
  let raw = '';
  if (store) {
    try {
      raw = store.getItem(PREFIX + name) ?? '';
    } catch {
      raw = memory.get(name) ?? '';
    }
  } else {
    raw = memory.get(name) ?? '';
  }
  const value = typeof raw === 'string' ? raw.trim() : '';
  return validators[name](value) ? value : '';
}

export function setSessionKey(name, value) {
  if (!Object.hasOwn(validators, name)) return false;
  const cleaned = typeof value === 'string' ? value.trim() : '';
  if (!cleaned) {
    clearSessionKey(name);
    return false;
  }
  if (!validators[name](cleaned)) return false;
  memory.set(name, cleaned);
  const store = storage();
  if (store) {
    try {
      store.setItem(PREFIX + name, cleaned);
    } catch {
      // Keep the in-memory fallback when browser storage is blocked or full.
    }
  }
  return true;
}

export function clearSessionKey(name) {
  if (!Object.hasOwn(validators, name)) return;
  memory.delete(name);
  const store = storage();
  if (store) {
    try {
      store.removeItem(PREFIX + name);
    } catch {
      // Ignore storage access errors during cleanup.
    }
  }
}

export function clearAllSessionKeys() {
  for (const name of Object.keys(validators)) clearSessionKey(name);
}

export function hasSessionKey(name) {
  return Boolean(getSessionKey(name));
}
