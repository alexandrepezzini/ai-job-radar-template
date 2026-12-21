import {renderStatusBanner} from './status-banner.mjs';
import {resolveInitialLocale, saveLocalePreference} from './locale-pref.mjs';
import {DEMO_COPY} from './demo-data.mjs';

const copy = {
  'en-US': {
    title: 'Set up AI Job Radar', language: 'Language',
    intro: 'Set up your private remote job radar in the browser or locally on your computer.',
    accountTitle: '1. Check your GitHub account', account: 'Already signed in to GitHub? Skip to Step 2.',
    beginner: 'I don’t have an account yet',
    signupHelp: 'Create a free account, verify your email, then sign in and return here.',
    signup: 'Create a GitHub account',
    repoTitle: '2. Create your private copy',
    privacy: 'On GitHub, choose Private before creating the repository. Do not select Public. The local wizard will independently verify that your copy is private before publishing anything.',
    create: 'Create a copy on GitHub (new tab)',
    destination: 'To set up optional publishing, enter the owner and repository name exactly as shown in your new GitHub URL. Leave both blank for local-only setup. Do not enter a password or token here.',
    owner: 'Repository owner', repo: 'Repository name',
    setupTitle: '3. Install and start the wizard',
    choose: 'Pick your operating system if the selection below is incorrect.',
    whatRuns: 'The command downloads the public template, creates a new local folder and Python environment, installs the locked dependencies, and starts the wizard. Read the command before running it. It does not publish to GitHub.',
    paste: 'Copy the line below, paste it into your terminal, and press Enter. When setup starts, open the local address printed in the terminal. Do not share that address.',
    copy: 'Copy setup command', copied: 'Setup command copied.',
    copyFailed: 'Could not copy automatically. Select and copy the command manually.',
    invalid: 'Enter a valid GitHub owner and repository name, or leave both blank. Do not use the public template as your destination.',
    windows: 'Open PowerShell from the Start menu. If Python 3.12 is missing, the command tries to install it with Windows Package Manager (winget). If prompted or not found afterward, install Python 3.12, reopen PowerShell, and try again.',
    macos: 'Open Terminal from Applications → Utilities. Install Python 3.12 from python.org first if needed.',
    linux: 'Open Terminal. Install Python 3.12 with venv support, curl, and unzip using your distribution’s package manager first if needed.',
  },
  'pt-BR': {
    title: 'Configure o AI Job Radar', language: 'Idioma',
    intro: 'Configure seu radar privado de vagas remotas no navegador ou no seu computador.',
    accountTitle: '1. Confira sua conta no GitHub', account: 'Já entrou no GitHub? Vá para a etapa 2.',
    beginner: 'Ainda não tenho uma conta',
    signupHelp: 'Crie uma conta gratuita, confirme seu e-mail, entre no GitHub e volte aqui.',
    signup: 'Criar uma conta no GitHub',
    repoTitle: '2. Crie sua cópia privada',
    privacy: 'No GitHub, escolha Private (privado) antes de criar o repositório. Não escolha Public. O assistente local verificará se sua cópia é privada antes de publicar qualquer arquivo.',
    create: 'Criar uma cópia no GitHub (nova aba)',
    destination: 'Para configurar a publicação opcional, informe o proprietário e o nome do repositório como aparecem na URL da sua nova cópia. Deixe os dois campos em branco para configurar apenas localmente. Não informe senhas nem tokens aqui.',
    owner: 'Proprietário do repositório', repo: 'Nome do repositório',
    setupTitle: '3. Instale e abra o assistente',
    choose: 'Escolha seu sistema operacional se a seleção abaixo estiver incorreta.',
    whatRuns: 'O comando baixa o template público, cria uma pasta e um ambiente Python novos, instala as dependências fixadas e abre o assistente. Leia o comando antes de executá-lo. Ele não publica no GitHub.',
    paste: 'Copie a linha abaixo, cole no terminal e pressione Enter. Quando o assistente iniciar, abra o endereço local mostrado no terminal. Não compartilhe esse endereço.',
    copy: 'Copiar comando de instalação', copied: 'Comando de instalação copiado.',
    copyFailed: 'Não foi possível copiar automaticamente. Selecione e copie o comando manualmente.',
    invalid: 'Informe um proprietário e um nome de repositório válidos do GitHub ou deixe os dois campos em branco. Não use o template público como destino.',
    windows: 'Abra o PowerShell no menu Iniciar. Se o Python 3.12 não estiver instalado, o comando tenta instalá-lo com o winget. Se precisar concluir a instalação ou se o Python continuar indisponível, instale o Python 3.12, reabra o PowerShell e tente novamente.',
    macos: 'Abra o Terminal em Aplicativos → Utilitários. Se necessário, instale primeiro o Python 3.12 pelo python.org.',
    linux: 'Abra o Terminal. Se necessário, use o gerenciador de pacotes da sua distribuição para instalar o Python 3.12 com suporte a venv, curl e unzip.',
  },
  'es-MX': {
    title: 'Configura AI Job Radar', language: 'Idioma',
    intro: 'Configura tu radar privado de empleos remotos en el navegador o en tu computadora.',
    accountTitle: '1. Revisa tu cuenta de GitHub', account: '¿Ya iniciaste sesión en GitHub? Ve al paso 2.',
    beginner: 'Todavía no tengo una cuenta',
    signupHelp: 'Crea una cuenta gratuita, verifica tu correo, inicia sesión y regresa aquí.',
    signup: 'Crear una cuenta de GitHub',
    repoTitle: '2. Crea tu copia privada',
    privacy: 'En GitHub, elige Private (privado) antes de crear el repositorio. No elijas Public. El asistente local verificará que tu copia sea privada antes de publicar cualquier archivo.',
    create: 'Crear una copia en GitHub (pestaña nueva)',
    destination: 'Para configurar la publicación opcional, escribe el propietario y el nombre del repositorio tal como aparecen en la URL de tu nueva copia. Deja ambos campos en blanco para configurar solo en tu equipo. No ingreses contraseñas ni tokens aquí.',
    owner: 'Propietario del repositorio', repo: 'Nombre del repositorio',
    setupTitle: '3. Instala y abre el asistente',
    choose: 'Elige tu sistema operativo si la opción seleccionada no es la correcta.',
    whatRuns: 'El comando descarga la plantilla pública, crea una carpeta y un entorno de Python nuevos, instala las dependencias con versiones fijas y abre el asistente. Lee el comando antes de ejecutarlo. No publica en GitHub.',
    paste: 'Copia la línea de abajo, pégala en la terminal y presiona Enter. Cuando se inicie el asistente, abre la dirección local indicada en la terminal. No compartas esa dirección.',
    copy: 'Copiar comando de instalación', copied: 'Comando de instalación copiado.',
    copyFailed: 'No se pudo copiar automáticamente. Selecciona y copia el comando de forma manual.',
    invalid: 'Escribe un propietario y un nombre de repositorio válidos de GitHub o deja ambos campos en blanco. No uses la plantilla pública como destino.',
    windows: 'Abre PowerShell desde el menú Inicio. Si no tienes Python 3.12, el comando intenta instalarlo con winget. Si necesitas terminar la instalación o si Python sigue sin estar disponible, instala Python 3.12, vuelve a abrir PowerShell e inténtalo otra vez.',
    macos: 'Abre Terminal en Aplicaciones → Utilidades. Si lo necesitas, instala primero Python 3.12 desde python.org.',
    linux: 'Abre Terminal. Si es necesario, instala Python 3.12 con soporte para venv, curl y unzip con el administrador de paquetes de tu distribución.',
  },
};

const byId = id => document.getElementById(id);
const systems = ['windows', 'macos', 'linux'];
const platform = navigator.userAgentData?.platform || navigator.platform || '';
let system = /win/i.test(platform) ? 'windows' : /mac/i.test(platform) ? 'macos' : /linux/i.test(platform) ? 'linux' : 'windows';
byId('locale').value = resolveInitialLocale();
const source = 'https://codeload.github.com/alexandrepezzini/ai-job-radar-template/zip/refs/heads/main';

function windowsCommand(destination) {
  return [
    '& { $ErrorActionPreference="Stop"',
    '$python = Join-Path $env:LOCALAPPDATA "Programs\\Python\\Python312\\python.exe"',
    '$launcher = Get-Command py.exe -ErrorAction SilentlyContinue',
    'if ($launcher) { $path = & $launcher.Source -3.12 -c "import sys; print(sys.executable)"; if ($LASTEXITCODE -eq 0) { $python = $path } }',
    'if (!(Test-Path -LiteralPath $python)) { winget install --id Python.Python.3.12 --exact --source winget; if ($LASTEXITCODE -ne 0) { throw "Python 3.12 installation failed" } }',
    'if (!(Test-Path -LiteralPath $python)) { throw "Reopen PowerShell after installing Python 3.12" }',
    '$dir = Join-Path $HOME ("ai-job-radar-" + [guid]::NewGuid().ToString("N"))',
    'New-Item -ItemType Directory -Path $dir | Out-Null',
    '$zip = Join-Path $dir "template.zip"',
    `Invoke-WebRequest -UseBasicParsing -MaximumRedirection 0 -Uri '${source}' -OutFile $zip`,
    'Expand-Archive -LiteralPath $zip -DestinationPath $dir',
    'Remove-Item -LiteralPath $zip',
    'Set-Location -LiteralPath (Join-Path $dir "ai-job-radar-template-main")',
    '& $python -m venv .venv', 'if ($LASTEXITCODE -ne 0) { throw "venv setup failed" }',
    '& .\\.venv\\Scripts\\python.exe -m pip install --require-hashes -r requirements.lock',
    'if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed" }',
    `$env:AI_JOB_RADAR_SETUP_REPO = '${destination}'`, '& .\\.venv\\Scripts\\python.exe web_setup.py }',
  ].join('; ');
}

function unixCommand(destination) {
  return [
    "bash -c 'set -e", 'command -v python3.12 >/dev/null', 'command -v curl >/dev/null', 'command -v unzip >/dev/null',
    'dir=$(mktemp -d "$HOME/ai-job-radar.XXXXXX")',
    `curl -fSs --proto "=https" --max-time 120 "${source}" -o "$dir/template.zip"`,
    'unzip -q "$dir/template.zip" -d "$dir"', 'rm "$dir/template.zip"',
    'cd "$dir/ai-job-radar-template-main"', 'python3.12 -m venv .venv',
    '.venv/bin/python -m pip install --require-hashes -r requirements.lock',
    `AI_JOB_RADAR_SETUP_REPO="${destination}" .venv/bin/python web_setup.py'`,
  ].join('; ');
}

let copyRevision = 0;
function render() {
  copyRevision++;
  const locale = byId('locale').value;
  const guide = {
    'en-US': {
      theme: 'Theme', themeAuto: 'Auto (system)', themeLight: 'Light', themeDark: 'Dark',
      siteStorage: 'No storage on this site', privatePublishing: 'Optional private GitHub publishing',
      setupModes: 'Browser or terminal setup', browserCta: 'Configure Online in Browser',
      optional: 'Optional for local setup', formatAccepted: 'Name format accepted', commandReady: 'Command ready',
      jumpSetup: 'Go to Step 3', terminal: 'Terminal',
      modeTitle: 'Choose how to use the radar', localTitle: 'Test on your computer',
      localMode: 'Skip Steps 1 and 2 and run the command in Step 3. No GitHub account or credentials are required for local setup.',
      cloudTitle: 'Run scheduled searches on GitHub',
      cloudMode: 'Create a private copy and enable GitHub Actions. Prepare your files in the browser, then publish to the verified private copy or download them and upload them manually. Configure your notification secrets in the private copy. Never upload personal files to the public template.',
      atsOptimizer: 'ATS Résumé Optimizer',
      browserProfile: 'Prepare a profile in your browser (no installation)',
    },
    'pt-BR': {
      theme: 'Tema', themeAuto: 'Automático (sistema)', themeLight: 'Claro', themeDark: 'Escuro',
      siteStorage: 'Este site não armazena dados', privatePublishing: 'Publicação opcional em um repositório privado no GitHub',
      setupModes: 'Configuração pelo navegador ou terminal', browserCta: 'Configurar no navegador',
      optional: 'Opcional para a configuração local', formatAccepted: 'Formato dos nomes aceito', commandReady: 'Comando pronto',
      jumpSetup: 'Ir para a etapa 3', terminal: 'Terminal',
      modeTitle: 'Escolha como usar o radar', localTitle: 'Testar no seu computador',
      localMode: 'Pule as etapas 1 e 2 e execute o comando da etapa 3. A configuração local não exige conta no GitHub nem credenciais.',
      cloudTitle: 'Ativar buscas agendadas no GitHub',
      cloudMode: 'Crie uma cópia privada e habilite o GitHub Actions. Prepare os arquivos no navegador e publique-os na cópia privada verificada, ou baixe-os para enviá-los manualmente. Configure os secrets de notificação na cópia privada. Nunca envie arquivos pessoais ao template público.',
      atsOptimizer: 'Otimizador de Currículo ATS',
      browserProfile: 'Prepare seu perfil no navegador (sem instalação)',
    },
    'es-MX': {
      theme: 'Tema', themeAuto: 'Automático (sistema)', themeLight: 'Claro', themeDark: 'Oscuro',
      siteStorage: 'Este sitio no almacena datos', privatePublishing: 'Publicación opcional en un repositorio privado en GitHub',
      setupModes: 'Configuración desde el navegador o la terminal', browserCta: 'Configurar en el navegador',
      optional: 'Opcional para la configuración local', formatAccepted: 'Formato de nombres aceptado', commandReady: 'Comando listo',
      jumpSetup: 'Ir al paso 3', terminal: 'Terminal',
      modeTitle: 'Elige cómo usar el radar', localTitle: 'Probar en tu computadora',
      localMode: 'Omite los pasos 1 y 2 y ejecuta el comando del paso 3. La configuración local no requiere una cuenta de GitHub ni credenciales.',
      cloudTitle: 'Activar búsquedas programadas en GitHub',
      cloudMode: 'Crea una copia privada y habilita GitHub Actions. Prepara los archivos en el navegador y publícalos en la copia privada verificada, o descárgalos para subirlos manualmente. Configura los secretos de notificación en la copia privada. Nunca subas archivos personales a la plantilla pública.',
      atsOptimizer: 'Optimizador de Currículum ATS',
      browserProfile: 'Prepara tu perfil en el navegador (sin instalación)',
    },
  };
  const entry = {
    'en-US': ['Configure Online in Browser (No Installation Required)', 'Alternative: Run Wizard Locally via Terminal (Python 3.12)', 'GitHub repository URL or owner/repo', 'Paste the GitHub repository URL or enter owner/repo. Leave blank for local-only setup. Do not enter credentials here.'],
    'pt-BR': ['Configurar online no navegador (sem instalação)', 'Alternativa: executar o assistente localmente pelo terminal (Python 3.12)', 'URL do repositório do GitHub ou proprietário/nome', 'Cole a URL do repositório ou informe proprietário/nome. Deixe em branco para configurar só localmente. Não informe credenciais aqui.'],
    'es-MX': ['Configurar en el navegador (sin instalación)', 'Alternativa: ejecutar el asistente local desde la terminal (Python 3.12)', 'URL del repositorio de GitHub o propietario/nombre', 'Pega la URL del repositorio o escribe propietario/nombre. Déjalo vacío para una configuración solo local. No ingreses credenciales aquí.'],
  };
  const [browserProfile, localAlternative, repoInput, destinationHelp] = entry[locale];
  const jobsViewer = {
    'en-US': 'View matched jobs and weekly audits',
    'pt-BR': 'Ver vagas encontradas e auditorias semanais',
    'es-MX': 'Ver vacantes encontradas y auditorías semanales',
  }[locale];
  const privacyMicrocopy = (DEMO_COPY[locale] ?? DEMO_COPY['en-US']).privacyMicrocopy;
  const text = {...copy[locale], ...guide[locale], browserProfile, localAlternative, repoInput, jobsViewer, destination: destinationHelp, privacyMicrocopy};
  document.documentElement.lang = locale;
  document.title = text.title;
  document.querySelectorAll('[data-t]').forEach(node => { node.textContent = text[node.dataset.t]; });
  byId('os-help').textContent = text[system];
  systems.forEach(id => {
    byId(id).setAttribute('aria-selected', String(id === system));
    byId(id).tabIndex = id === system ? 0 : -1;
  });
  byId('setup-panel').setAttribute('aria-labelledby', system);
  const input = byId('repo').value.trim();
  const url = /^https:\/\/github\.com\/([^/]+\/[^/]+)\/?$/i.exec(input);
  const destination = url ? url[1].replace(/\.git$/i, '') : input;
  const invalid = Boolean(input) && (!/^[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?\/[a-z0-9_.-]{1,100}$/i.test(destination) ||
    ['.', '..'].includes(destination.split('/')[1]) || destination.toLowerCase() === 'alexandrepezzini/ai-job-radar-template');
  byId('repo').setAttribute('aria-invalid', String(invalid));
  renderStatusBanner(byId('repo-preview'), invalid ? '' : destination, 'info');
  renderStatusBanner(byId('input-error'), invalid ? text.invalid : '', 'error');
  byId('copy').disabled = invalid;
  renderStatusBanner(byId('status'), '');
  const target = invalid ? '' : destination;
  byId('command').textContent = invalid ? '' : (system === 'windows' ? windowsCommand(target) : unixCommand(target));
  document.querySelector('.terminal-shell').textContent = system === 'windows' ? 'PowerShell' : `${text.terminal} / Bash`;
  document.querySelector('[data-t="formatAccepted"]').hidden = invalid || !target;
  document.querySelector('[data-t="commandReady"]').hidden = invalid;
}

for (const id of systems) {
  byId(id).addEventListener('click', () => { system = id; render(); });
  byId(id).addEventListener('keydown', event => {
    const index = systems.indexOf(id);
    const next = {ArrowLeft: (index + 2) % 3, ArrowRight: (index + 1) % 3, Home: 0, End: 2}[event.key];
    if (typeof next !== 'number') return;
    event.preventDefault(); system = systems[next]; render(); byId(system).focus();
  });
}
byId('locale').addEventListener('change', () => { saveLocalePreference(byId('locale').value); render(); });
byId('repo').addEventListener('input', render);
byId('copy').addEventListener('click', async () => {
  const attempt = ++copyRevision;
  renderStatusBanner(byId('status'), '');
  let result = 'copied';
  try { await navigator.clipboard.writeText(byId('command').textContent); }
  catch { result = 'copyFailed'; }
  if (attempt === copyRevision) {
    renderStatusBanner(byId('status'), copy[byId('locale').value][result], result === 'copied' ? 'success' : 'error');
  }
});
render();
