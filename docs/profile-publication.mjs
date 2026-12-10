import { publishProfile, repositoryName, verifyRepository } from './github-publication.mjs';

const copy = {
  'en-US': {
    publishTitle: '4. Publish to a private GitHub repository (optional)',
    tokenHelp: 'Use a short-lived fine-grained token limited to your private copy, with Contents: Read and write and Metadata: Read. No Secrets or Actions permission is needed here. The field clears after each request. Enter the token again to publish.',
    githubRepo: 'Private repository (owner/name)', githubToken: 'Fine-grained GitHub token',
    verify: 'Verify private repository', publish: 'Publish reviewed files',
    privacyHelp: 'Redaction removes common identifiers but does not anonymize the files. If you publish, only your reviewed user_profile.json and sanitized_resume.md go directly to the confirmed private repository and remain in its Git history. The token is used in memory only. Do not make the repository public.',
    consent: 'I understand how my data will be handled and consent to publishing these files to the verified private destination.',
    verified: 'Verified private destination and default branch:', missingToken: 'Enter your fine-grained token.',
    invalidRepo: 'Enter your private repository as owner/name. The public template is not allowed.',
    privateRequired: 'GitHub did not confirm the requested private repository and default branch. Publication is blocked.',
    targetChanged: 'The destination or branch changed. Verify the repository again before publishing.',
    verifying: 'Verifying the repository with GitHub…', publishing: 'Publishing the two reviewed files…',
    published: 'Both reviewed files were published in one commit.',
    githubRequest: 'GitHub did not confirm the operation. Check your token and repository settings. If you pressed Publish, check the destination before trying again.',
  },
  'pt-BR': {
    publishTitle: '4. Publique em um repositório privado do GitHub (opcional)',
    tokenHelp: 'Use um token granular de curta duração, limitado à sua cópia privada, com Contents: Read and write e Metadata: Read. Não é preciso dar acesso a Secrets ou Actions aqui. O campo é limpo após cada solicitação. Informe o token novamente para publicar.',
    githubRepo: 'Repositório privado (proprietário/nome)', githubToken: 'Token granular do GitHub',
    verify: 'Verificar repositório privado', publish: 'Publicar arquivos revisados',
    privacyHelp: 'A remoção de identificadores comuns não anonimiza os arquivos. Se você publicar, apenas os arquivos revisados user_profile.json e sanitized_resume.md vão diretamente ao repositório privado confirmado e ficam no histórico do Git. O token é usado apenas em memória. Não torne o repositório público.',
    consent: 'Entendo como meus dados serão tratados e autorizo a publicação destes arquivos no destino privado verificado.',
    verified: 'Destino privado e branch padrão verificados:', missingToken: 'Informe seu token granular.',
    invalidRepo: 'Informe seu repositório privado como proprietário/nome. O template público não é permitido.',
    privateRequired: 'O GitHub não confirmou o repositório privado solicitado e a branch padrão. A publicação foi bloqueada.',
    targetChanged: 'O destino ou a branch mudou. Verifique o repositório novamente antes de publicar.',
    verifying: 'Verificando o repositório no GitHub…', publishing: 'Publicando os dois arquivos revisados…',
    published: 'Os dois arquivos revisados foram publicados em um único commit.',
    githubRequest: 'O GitHub não confirmou a operação. Confira o token e as configurações. Se clicou em Publicar, confira o destino antes de tentar novamente.',
  },
  'es-MX': {
    publishTitle: '4. Publica en un repositorio privado de GitHub (opcional)',
    tokenHelp: 'Usa un token granular de corta duración, limitado a tu copia privada, con Contents: Read and write y Metadata: Read. Aquí no se necesita acceso a Secrets ni Actions. El campo se limpia después de cada solicitud. Vuelve a ingresar el token para publicar.',
    githubRepo: 'Repositorio privado (propietario/nombre)', githubToken: 'Token granular de GitHub',
    verify: 'Verificar repositorio privado', publish: 'Publicar archivos revisados',
    privacyHelp: 'Eliminar identificadores comunes no anonimiza los archivos. Si publicas, solo tus archivos revisados user_profile.json y sanitized_resume.md van directamente al repositorio privado confirmado y quedan en el historial de Git. El token solo se usa en memoria. No hagas público el repositorio.',
    consent: 'Entiendo cómo se tratarán mis datos y autorizo la publicación de estos archivos en el destino privado verificado.',
    verified: 'Destino privado y rama predeterminada verificados:', missingToken: 'Ingresa tu token granular.',
    invalidRepo: 'Ingresa tu repositorio privado como propietario/nombre. No se permite la plantilla pública.',
    privateRequired: 'GitHub no confirmó el repositorio privado solicitado y la rama predeterminada. Se bloqueó la publicación.',
    targetChanged: 'El destino o la rama cambió. Verifica el repositorio de nuevo antes de publicar.',
    verifying: 'Verificando el repositorio en GitHub…', publishing: 'Publicando los dos archivos revisados…',
    published: 'Los dos archivos revisados se publicaron en un solo commit.',
    githubRequest: 'GitHub no confirmó la operación. Revisa el token y la configuración. Si hiciste clic en Publicar, revisa el destino antes de intentarlo de nuevo.',
  },
};

export function setupPublication({get, reviewed, files}) {
  const controls = get('publish-controls');
  const field = get('github-token');
  const repo = get('github-repo');
  const verified = get('verified-destination');
  const consent = get('publish-consent');
  const status = get('publication-status');
  let destination = null;
  let busy = false;
  let message = '';

  function render() {
    const text = copy[get('locale').value];
    get('publication').querySelectorAll('[data-t]').forEach(node => { node.textContent = text[node.dataset.t]; });
    controls.setAttribute('aria-busy', String(busy));
    verified.hidden = !destination;
    verified.textContent = destination ? `${text.verified} ${destination.name} (${destination.branch})` : '';
    get('publish').disabled = !(destination && !busy && reviewed() && consent.checked);
    get('verify-repo').disabled = busy;
    consent.disabled = busy || !destination;
    repo.disabled = field.disabled = busy;
    status.textContent = message ? text[message] : '';
  }
  function reset() {
    consent.checked = false;
    if (!busy) message = '';
    render();
  }
  repo.addEventListener('input', () => { destination = null; field.value = ''; reset(); });
  consent.addEventListener('change', render);
  function failure(error) {
    const code = error?.message;
    message = ['invalidRepo', 'privateRequired', 'targetChanged', 'missingToken'].includes(code) ? code : 'githubRequest';
  }
  get('verify-repo').addEventListener('click', async () => {
    if (busy) return;
    destination = null;
    consent.checked = false;
    const credential = field.value.trim();
    field.value = '';
    busy = true;
    message = 'verifying';
    render();
    try {
      const name = repositoryName(repo.value);
      if (!credential) throw new Error('missingToken');
      destination = await verifyRepository(name, credential);
      message = '';
    } catch (error) { failure(error); }
    finally { busy = false; render(); field.focus(); }
  });
  get('publish').addEventListener('click', async () => {
    if (!destination || busy || !reviewed() || !consent.checked) return;
    const credential = field.value.trim();
    field.value = '';
    if (!credential) { message = 'missingToken'; render(); field.focus(); return; }
    const snapshot = files();
    if (!snapshot) { get('status').focus(); return; }
    const target = destination;
    destination = null;
    consent.checked = false;
    busy = true;
    message = 'publishing';
    render();
    try {
      await publishProfile(target, credential, snapshot.profile, snapshot.resume);
      message = 'published';
    } catch (error) { failure(error); }
    finally { busy = false; render(); status.focus(); }
  });
  addEventListener('pagehide', () => { field.value = ''; destination = null; reset(); });
  render();
  return {render, reset};
}
