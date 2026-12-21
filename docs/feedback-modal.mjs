import {FEEDBACK_ISSUE_REPO, WEB3FORMS_ACCESS_KEY, WEB3FORMS_ENDPOINT} from './feedback-config.mjs';

const copy = {
  'en-US': [
    'Feedback', 'Category', 'Bug', 'Suggestion', 'Praise', 'Message', 'Email (optional)',
    'Leave blank to stay anonymous. Include only the information you want to share.',
    'Send feedback', 'Close', 'Sending…', 'Feedback sent.', 'Wait 30 seconds between submissions.',
    'Feedback could not be sent. You can open a public GitHub issue instead.', 'Open GitHub Issue',
    'Remove credentials from your feedback before sending.',
  ],
  'pt-BR': [
    'Feedback', 'Categoria', 'Erro', 'Sugestão', 'Elogio', 'Mensagem', 'E-mail (opcional)',
    'Deixe em branco para manter o anonimato. Inclua apenas as informações que deseja compartilhar.',
    'Enviar feedback', 'Fechar', 'Enviando…', 'Feedback enviado.', 'Aguarde 30 segundos entre envios.',
    'Não foi possível enviar o feedback. Você pode abrir um issue público no GitHub.', 'Abrir issue no GitHub',
    'Remova as credenciais antes de enviar o feedback.',
  ],
  'es-MX': [
    'Comentarios', 'Categoría', 'Error', 'Sugerencia', 'Elogio', 'Mensaje', 'Correo (opcional)',
    'Déjalo en blanco para mantener el anonimato. Incluye solo la información que quieras compartir.',
    'Enviar comentarios', 'Cerrar', 'Enviando…', 'Comentarios enviados.', 'Espera 30 segundos entre envíos.',
    'No se pudieron enviar los comentarios. Puedes abrir un issue público en GitHub.', 'Abrir issue en GitHub',
    'Quita las credenciales antes de enviar los comentarios.',
  ],
};
const categories = ['bug', 'suggestion', 'praise'];
const credential = /(?:github_pat_|gh[pousr]_|AIza)[A-Za-z0-9_-]{16,}/u;
let lastAttempt = -Infinity;

function add(parent, tag, text = '', attributes = {}) {
  const node = document.createElement(tag);
  node.textContent = text;
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  parent.append(node);
  return node;
}

export function openFeedback(trigger, selectedLocale, activeRoute) {
  for (const stale of document.querySelectorAll('dialog.feedback-dialog:not([open])')) stale.remove();
  if (document.querySelector('dialog.feedback-dialog[open]')) return;
  const locale = Object.hasOwn(copy, selectedLocale) ? selectedLocale : 'en-US';
  const page = /^(?:index|setup|profile|jobs|ats-optimizer)\.html$/u.test(activeRoute) ? activeRoute : 'index.html';
  const [heading, categoryLabel, bug, suggestion, praise, messageLabel, emailLabel, privacy, send, close,
    sending, sent, cooldown, failed, issueLabel, removeCredentials] = copy[locale] ?? copy['en-US'];
  const dialog = add(document.body, 'dialog', '', {class: 'feedback-dialog', 'aria-labelledby': 'feedback-title'});
  add(dialog, 'h2', heading, {id: 'feedback-title'});
  const form = add(dialog, 'form');
  add(form, 'label', categoryLabel, {for: 'feedback-category'});
  const category = add(form, 'select', '', {id: 'feedback-category'});
  for (const [index, label] of [bug, suggestion, praise].entries()) {
    add(category, 'option', label, {value: categories[index]});
  }
  add(form, 'label', messageLabel, {for: 'feedback-message'});
  const message = add(form, 'textarea', '', {id: 'feedback-message', maxlength: '1500', rows: '5', required: ''});
  add(form, 'label', emailLabel, {for: 'feedback-email'});
  const email = add(form, 'input', '', {
    id: 'feedback-email', type: 'email', maxlength: '254', 'aria-describedby': 'feedback-privacy',
  });
  add(form, 'p', privacy, {id: 'feedback-privacy'});
  const botcheck = add(form, 'input', '', {type: 'checkbox', name: 'botcheck', hidden: '', tabindex: '-1'});
  const status = add(form, 'p', '', {role: 'status', 'aria-atomic': 'true'});
  const actions = add(form, 'div', '', {class: 'feedback-actions'});
  const submit = add(actions, 'button', send, {type: 'submit'});
  const dismiss = add(actions, 'button', close, {type: 'button'});
  const issue = add(actions, 'a', issueLabel, {
    hidden: '', target: '_blank', rel: 'noopener noreferrer', referrerpolicy: 'no-referrer',
  });
  const pending = new AbortController();

  function fallback() {
    const url = new URL(`https://github.com/${FEEDBACK_ISSUE_REPO}/issues/new`);
    url.searchParams.set('title', `[Feedback] ${category.value}`);
    url.searchParams.set('body', `Page: ${page}\nLocale: ${locale}\n\n`);
    issue.href = url.href;
    issue.hidden = false;
    status.textContent = failed;
  }

  dismiss.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => {
    pending.abort();
    dialog.remove();
    if (!document.querySelector('dialog.feedback-dialog[open]')) trigger.focus();
  }, {once: true});
  dialog.addEventListener('keydown', event => {
    if (event.key !== 'Tab') return;
    const tabs = [...form.querySelectorAll('select, textarea, input:not([hidden]), button, a[href]')]
      .filter(node => !node.disabled && !node.hidden);
    const first = tabs[0], last = tabs.at(-1);
    if (document.activeElement !== (event.shiftKey ? first : last)) return;
    event.preventDefault();
    (event.shiftKey ? last : first).focus();
  });
  category.addEventListener('change', () => { if (!issue.hidden) fallback(); });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const text = message.value.trim();
    const address = email.value.trim();
    if (submit.disabled || botcheck.checked || !text || text.length > 1500 || !categories.includes(category.value)) return;
    if (credential.test(text) || credential.test(address)) { status.textContent = removeCredentials; return; }
    if (!WEB3FORMS_ACCESS_KEY) { fallback(); return; }
    if (Date.now() - lastAttempt < 30_000) { status.textContent = cooldown; return; }
    lastAttempt = Date.now();
    submit.disabled = true;
    issue.hidden = true;
    status.textContent = sending;
    try {
      const response = await fetch(WEB3FORMS_ENDPOINT, {
        method: 'POST', headers: {'Content-Type': 'application/json', Accept: 'application/json'},
        credentials: 'omit', referrerPolicy: 'no-referrer', redirect: 'error',
        signal: AbortSignal.any([pending.signal, AbortSignal.timeout(10_000)]),
        body: JSON.stringify({
          access_key: WEB3FORMS_ACCESS_KEY, subject: `AI Job Radar feedback: ${category.value}`,
          message: text, category: category.value, page, locale, botcheck: false, ...(address ? {email: address} : {}),
        }),
      });
      if (!response.ok || (await response.json()).success !== true) throw Error();
      form.reset();
      status.textContent = sent;
    } catch {
      if (!pending.signal.aborted) fallback();
    } finally {
      submit.disabled = false;
    }
  });
  if (!WEB3FORMS_ACCESS_KEY) fallback();
  dialog.showModal();
  category.focus();
}
