const icons = Object.freeze({
  info: 'M12 11v5m0-8h.01 M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z',
  success: 'm8 12 3 3 5-6 M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z',
  warning: 'M12 9v4m0 4h.01 M10.3 4.5a2 2 0 0 1 3.4 0l7.5 13A2 2 0 0 1 19.5 20h-15a2 2 0 0 1-1.7-2.5Z',
  error: 'm9 9 6 6m0-6-6 6 M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z',
  progress: 'M21 12a9 9 0 1 1-9-9 M12 7v5l3 2',
});

/**
 * Keep both live regions mounted before inserting text. Empty regions are
 * visually clipped, not hidden from assistive technology. Only errors interrupt.
 * @param {HTMLElement} banner
 * @param {string} message Localized, user-facing plain text.
 * @param {'info' | 'success' | 'warning' | 'error' | 'progress'} [tone]
 */
export function renderStatusBanner(banner, message, tone = 'info') {
  const text = message?.trim() || '';
  const state = text ? tone : '';
  if (banner.dataset.tone !== state) banner.dataset.tone = state;
  if (state) {
    const icon = banner.querySelector('svg:not([data-icon="custom"]) path');
    if (icon && icon.getAttribute('d') !== icons[tone]) icon.setAttribute('d', icons[tone]);
  }
  for (const role of ['status', 'alert']) {
    const region = banner.querySelector(`[role="${role}"]`);
    const next = role === (tone === 'error' ? 'alert' : 'status') ? text : '';
    if (region && region.textContent !== next) region.textContent = next;
  }
}
