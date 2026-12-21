import {resolveInitialLocale, saveLocalePreference} from './locale-pref.mjs';

const copy = {
  'en-US': {
    primary: 'Primary', menu: 'Menu', feedback: 'Feedback', language: 'Language', theme: 'Theme',
    githubLabel: 'GitHub (Open Source, opens in a new tab)',
    themes: ['Auto', 'Light', 'Dark'],
    links: ['Profile Builder', 'Jobs & Audit', 'ATS Optimizer', 'Setup Guide'],
  },
  'pt-BR': {
    primary: 'Principal', menu: 'Menu', feedback: 'Feedback', language: 'Idioma', theme: 'Tema',
    githubLabel: 'GitHub (Código aberto, abre em uma nova aba)',
    themes: ['Automático', 'Claro', 'Escuro'],
    links: ['Criador de perfil', 'Vagas e auditoria', 'Otimizador ATS', 'Guia de instalação'],
  },
  'es-MX': {
    primary: 'Principal', menu: 'Menú', feedback: 'Comentarios', language: 'Idioma', theme: 'Tema',
    githubLabel: 'GitHub (Código abierto, abre en una pestaña nueva)',
    themes: ['Automático', 'Claro', 'Oscuro'],
    links: ['Creador de perfiles', 'Empleos y auditoría', 'Optimizador ATS', 'Guía de instalación'],
  },
};

const root = document.documentElement;
const shell = document.querySelector('.nav-shell');
const nav = shell.querySelector('nav');
const toggle = shell.querySelector('button');
const language = shell.querySelector('#locale, #language');
const theme = shell.querySelector('#theme');
const githubLink = shell.querySelector('.nav-shell-github');
const mobile = matchMedia('(width < 768px)');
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

function translate() {
  const strings = copy[language.value] ?? copy['en-US'];
  nav.setAttribute('aria-label', strings.primary);
  toggle.textContent = strings.menu;
  feedback.textContent = strings.feedback;
  if (githubLink) githubLink.setAttribute('aria-label', strings.githubLabel);
  language.labels[0].textContent = strings.language;
  theme.labels[0].textContent = strings.theme;
  for (const [index, link] of [...nav.querySelectorAll('a')].entries()) {
    if (strings.links[index]) link.textContent = strings.links[index];
  }
  for (const [index, option] of [...theme.options].entries()) {
    if (strings.themes[index]) option.textContent = strings.themes[index];
  }
}

if (root.dataset.navTheme !== 'page') {
  const themeKey = 'ai_job_radar_theme';
  function applyTheme(value) {
    theme.value = value === 'light' || value === 'dark' ? value : 'auto';
    if (theme.value === 'auto') delete root.dataset.theme;
    else root.dataset.theme = theme.value;
  }
  let savedTheme;
  try { savedTheme = localStorage.getItem(themeKey); } catch { /* Storage is optional. */ }
  applyTheme(savedTheme);
  theme.addEventListener('change', () => {
    applyTheme(theme.value);
    try { localStorage.setItem(themeKey, theme.value); } catch { /* Keep the current page override. */ }
  });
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
