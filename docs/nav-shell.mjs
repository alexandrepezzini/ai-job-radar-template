import {resolveInitialLocale, saveLocalePreference} from './locale-pref.mjs';

const copy = {
  'en-US': {
    primary: 'Primary', menu: 'Menu', feedback: 'Feedback', language: 'Language', theme: 'Theme',
    githubLabel: 'GitHub (Open Source, opens in a new tab)',
    themeSwitch: '{theme}: {current} (switch to {next})',
    themes: {auto: 'Auto', light: 'Light', dark: 'Dark'},
    links: {
      'index.html': 'Home',
      'profile.html': 'Profile Builder',
      'jobs.html': 'Jobs & Audit',
      'ats-optimizer.html': 'ATS Optimizer',
      'setup.html': 'Setup Guide',
    },
  },
  'pt-BR': {
    primary: 'Principal', menu: 'Menu', feedback: 'Feedback', language: 'Idioma', theme: 'Tema',
    githubLabel: 'GitHub (Código aberto, abre em uma nova aba)',
    themeSwitch: '{theme}: {current} (mudar para {next})',
    themes: {auto: 'Automático', light: 'Claro', dark: 'Escuro'},
    links: {
      'index.html': 'Início',
      'profile.html': 'Criador de perfil',
      'jobs.html': 'Vagas e auditoria',
      'ats-optimizer.html': 'Otimizador ATS',
      'setup.html': 'Guia de instalação',
    },
  },
  'es-MX': {
    primary: 'Principal', menu: 'Menú', feedback: 'Comentarios', language: 'Idioma', theme: 'Tema',
    githubLabel: 'GitHub (Código abierto, abre en una pestaña nueva)',
    themeSwitch: '{theme}: {current} (cambiar a {next})',
    themes: {auto: 'Automático', light: 'Claro', dark: 'Oscuro'},
    links: {
      'index.html': 'Inicio',
      'profile.html': 'Creador de perfiles',
      'jobs.html': 'Empleos y auditoría',
      'ats-optimizer.html': 'Optimizador ATS',
      'setup.html': 'Guía de instalación',
    },
  },
};

const themeOrder = ['auto', 'light', 'dark'];
const root = document.documentElement;
const shell = document.querySelector('.nav-shell');
const nav = shell.querySelector('nav');
const toggle = shell.querySelector('.nav-shell-toggle');
const language = shell.querySelector('#locale, #language');
const theme = shell.querySelector('#theme');
const githubLink = shell.querySelector('.nav-shell-github');
const mobile = matchMedia('(width < 960px)');
const feedback = document.createElement('button');
feedback.type = 'button';
feedback.className = 'nav-shell-feedback';
feedback.setAttribute('aria-haspopup', 'dialog');
shell.querySelector('.nav-shell-preferences').append(feedback);
feedback.addEventListener('click', async () => {
  if (feedback.getAttribute('aria-busy') === 'true' || document.querySelector('dialog.feedback-dialog[open]')) return;
  feedback.setAttribute('aria-busy', 'true');
  try {
    const {openFeedback} = await import('./feedback-modal.mjs');
    const currentHref = shell.querySelector('[aria-current="page"]')?.getAttribute('href') || 'index.html';
    openFeedback(feedback, language.value, currentHref);
  } finally {
    feedback.removeAttribute('aria-busy');
  }
});

let currentTheme = 'auto';

function routeKey(href) {
  return String(href || '').replace(/^\.\//u, '').split(/[?#]/u, 1)[0];
}

function updateThemeAria() {
  if (!theme) return;
  const strings = copy[language.value] ?? copy['en-US'];
  if (theme.tagName === 'SELECT') {
    if (theme.labels?.[0]) theme.labels[0].textContent = strings.theme;
    const labels = [strings.themes.auto, strings.themes.light, strings.themes.dark];
    for (const [index, option] of [...theme.options].entries()) {
      if (labels[index]) option.textContent = labels[index];
    }
    return;
  }
  const next = themeOrder[(themeOrder.indexOf(currentTheme) + 1) % themeOrder.length];
  const label = strings.themeSwitch
    .replace('{theme}', strings.theme)
    .replace('{current}', strings.themes[currentTheme])
    .replace('{next}', strings.themes[next]);
  theme.dataset.themeValue = currentTheme;
  theme.setAttribute('aria-label', label);
  theme.setAttribute('title', label);
}

function translate() {
  const strings = copy[language.value] ?? copy['en-US'];
  nav.setAttribute('aria-label', strings.primary);
  toggle.setAttribute('aria-label', strings.menu);
  toggle.setAttribute('title', strings.menu);
  feedback.textContent = strings.feedback;
  if (githubLink) githubLink.setAttribute('aria-label', strings.githubLabel);
  if (language.labels?.[0]) language.labels[0].textContent = strings.language;
  for (const link of nav.querySelectorAll('a')) {
    const key = routeKey(link.getAttribute('href'));
    if (Object.hasOwn(strings.links, key)) link.textContent = strings.links[key];
  }
  updateThemeAria();
}

if (root.dataset.navTheme !== 'page' && theme) {
  const themeKey = 'ai_job_radar_theme';
  function applyTheme(value) {
    currentTheme = value === 'light' || value === 'dark' ? value : 'auto';
    if (theme.tagName === 'SELECT') theme.value = currentTheme;
    root.classList.add('theme-switching');
    if (currentTheme === 'auto') delete root.dataset.theme;
    else root.dataset.theme = currentTheme;
    void root.offsetHeight;
    root.classList.remove('theme-switching');
    updateThemeAria();
  }
  let savedTheme;
  try { savedTheme = localStorage.getItem(themeKey); } catch { /* Storage is optional. */ }
  applyTheme(savedTheme);
  if (theme.tagName === 'SELECT') {
    theme.addEventListener('change', () => {
      applyTheme(theme.value);
      try { localStorage.setItem(themeKey, currentTheme); } catch { /* Keep the current page override. */ }
    });
  } else {
    theme.addEventListener('click', () => {
      const next = themeOrder[(themeOrder.indexOf(currentTheme) + 1) % themeOrder.length];
      applyTheme(next);
      try { localStorage.setItem(themeKey, currentTheme); } catch { /* Keep the current page override. */ }
    });
  }
}

function setExpanded(expanded) {
  toggle.setAttribute('aria-expanded', String(expanded));
}

const initialLocale = resolveInitialLocale();
if (language.value !== initialLocale) {
  language.value = initialLocale;
  language.dispatchEvent(new Event('change'));
}
language.addEventListener('change', () => {
  saveLocalePreference(language.value);
  translate();
});
translate();
toggle.addEventListener('click', () => setExpanded(toggle.getAttribute('aria-expanded') !== 'true'));
shell.addEventListener('keydown', event => {
  if (event.key !== 'Escape' || event.defaultPrevented || !mobile.matches ||
      toggle.getAttribute('aria-expanded') !== 'true') return;
  setExpanded(false);
  toggle.focus();
});
mobile.addEventListener('change', () => {
  if (mobile.matches && nav.contains(document.activeElement)) toggle.focus();
  if (!mobile.matches && document.activeElement === toggle) nav.querySelector('a').focus();
  setExpanded(false);
});
toggle.hidden = false;
shell.dataset.ready = '';
