const copy = {
  'en-US': {
    primary: 'Primary', menu: 'Menu', feedback: 'Feedback', language: 'Language', theme: 'Theme',
    themes: ['Auto', 'Light', 'Dark'],
    links: ['Setup Guide', 'Profile Builder', 'Jobs & Audit', 'ATS Optimizer'],
  },
  'pt-BR': {
    primary: 'Principal', menu: 'Menu', feedback: 'Feedback', language: 'Idioma', theme: 'Tema',
    themes: ['Automático', 'Claro', 'Escuro'],
    links: ['Guia de instalação', 'Criador de perfil', 'Vagas e auditoria', 'Otimizador ATS'],
  },
  'es-MX': {
    primary: 'Principal', menu: 'Menú', feedback: 'Comentarios', language: 'Idioma', theme: 'Tema',
    themes: ['Automático', 'Claro', 'Oscuro'],
    links: ['Guía de instalación', 'Creador de perfiles', 'Empleos y auditoría', 'Optimizador ATS'],
  },
};

const root = document.documentElement;
const shell = document.querySelector('.nav-shell');
const nav = shell.querySelector('nav');
const toggle = shell.querySelector('button');
const language = shell.querySelector('#locale, #language');
const theme = shell.querySelector('#theme');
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
    openFeedback(feedback, language.value, nav.querySelector('[aria-current="page"]').getAttribute('href'));
  } finally {
    feedback.removeAttribute('aria-busy');
  }
});

function translate() {
  const strings = copy[language.value] ?? copy['en-US'];
  nav.setAttribute('aria-label', strings.primary);
  toggle.textContent = strings.menu;
  feedback.textContent = strings.feedback;
  language.labels[0].textContent = strings.language;
  theme.labels[0].textContent = strings.theme;
  for (const [index, link] of [...nav.querySelectorAll('a')].entries()) {
    link.textContent = strings.links[index];
  }
  for (const [index, option] of [...theme.options].entries()) {
    option.textContent = strings.themes[index];
  }
}

// The guide initializes its theme in its existing CSP-hashed script.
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

language.addEventListener('change', translate);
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
