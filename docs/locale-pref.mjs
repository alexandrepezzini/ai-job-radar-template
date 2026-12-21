export const SUPPORTED_LOCALES = ['en-US', 'pt-BR', 'es-MX'];
export const LOCALE_STORAGE_KEY = 'ai_job_radar_locale';

export function detectBrowserLocale() {
  const candidates = Array.isArray(navigator.languages) && navigator.languages.length
    ? navigator.languages
    : [navigator.language || 'en-US'];
  for (const raw of candidates) {
    if (typeof raw !== 'string') continue;
    const base = raw.toLowerCase().split('-')[0];
    if (base === 'pt') return 'pt-BR';
    if (base === 'es') return 'es-MX';
    if (base === 'en') return 'en-US';
  }
  return 'en-US';
}

export function resolveInitialLocale() {
  try {
    const saved = localStorage.getItem(LOCALE_STORAGE_KEY);
    if (saved && SUPPORTED_LOCALES.includes(saved)) return saved;
  } catch {
    // Storage may be unavailable in restricted browser contexts.
  }
  return detectBrowserLocale();
}

export function saveLocalePreference(value) {
  if (!SUPPORTED_LOCALES.includes(value)) return;
  try {
    localStorage.setItem(LOCALE_STORAGE_KEY, value);
  } catch {
    // Keep in-page selection when storage is unavailable.
  }
}
