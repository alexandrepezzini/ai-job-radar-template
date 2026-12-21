import {renderStatusBanner} from './status-banner.mjs';
import { extractPdf } from './pdf-extract.mjs';
import { makeProfile, prepareReviewText, readConnectionsFile, redactionMarkers } from './profile-data.mjs';
import { setupPublication } from './profile-publication.mjs';
import { setupGemini } from './profile-gemini.mjs';
import { clearAllSessionKeys, clearSessionKey, getSessionKey, setSessionKey } from './session-keys.mjs';
import {
  buildLinkedInSearch,
  newRoleTitles,
  suggestAdjacentTitles,
  reviewHeading,
  suggestProfile,
} from './profile-suggestions.mjs';
import {resolveInitialLocale, saveLocalePreference} from './locale-pref.mjs';
import {DEMO_COPY, DEMO_PROFILE, clearDemoQueryParam, isDemoRequested} from './demo-data.mjs';

const interfaceCopy = {
  'en-US': {
    suggestTitles: 'Suggest more job titles', addTitle: 'Add', noTitleSuggestions: 'No new titles for these skills and roles.',
    eyebrow: 'AI Job Radar / Profile builder',
    privacy: 'Original documents are processed locally in this tab. The optional Gemini draft sends only the excerpt you review and approve. You can download the reviewed files without uploading them. Publishing reviewed files to a private GitHub repository is optional and requires your consent. Redaction is not anonymization.',
    filePrompt: 'Choose or drop a file', noFile: 'No file selected', singleFile: 'Drop one file at a time in each box.',
    documentsBadge: 'Text extracted', reviewBadge: 'Review confirmed', exportBadge: 'Ready to download',
    geminiSessionActive: 'Gemini key available in this tab.', clearGeminiKey: 'Clear Gemini key',
    suggestionsHelp: 'Extraction fills or refreshes suggestions from the redacted text without replacing your entered titles or edited skills. Dates can suggest whole years when a role clearly lists or uses a skill. In suggestions, 0 means unknown, not zero experience. Review the results before exporting.',
    linkedinTitle: 'Search for remote jobs on LinkedIn',
    linkedinHelp: 'The search uses only your selected job titles and remote region. LinkedIn receives these terms only when you open the link. No GitHub token is needed.',
    linkedinEmpty: 'Enter at least one valid title to build a search link.', linkedinLink: 'Open LinkedIn search (new tab)',
  },
  'pt-BR': {
    suggestTitles: 'Sugerir mais cargos', addTitle: 'Adicionar', noTitleSuggestions: 'Nenhum cargo novo para estas competências e funções.',
    eyebrow: 'AI Job Radar / Criação de perfil',
    privacy: 'Os documentos originais são processados localmente nesta aba. O rascunho opcional do Gemini envia somente o trecho que você revisar e autorizar. Você pode baixar os arquivos revisados sem enviá-los. A publicação dos arquivos revisados em um repositório privado do GitHub é opcional e exige seu consentimento. Ocultar dados não é anonimizar.',
    filePrompt: 'Escolha ou solte um arquivo', noFile: 'Nenhum arquivo selecionado', singleFile: 'Solte apenas um arquivo de cada vez em cada caixa.',
    documentsBadge: 'Texto extraído', reviewBadge: 'Revisão confirmada', exportBadge: 'Pronto para baixar',
    geminiSessionActive: 'Chave do Gemini disponível nesta aba.', clearGeminiKey: 'Limpar chave do Gemini',
    suggestionsHelp: 'A extração preenche ou atualiza as sugestões do texto tratado sem substituir os cargos que você informou ou as competências que editou. As datas podem sugerir anos completos quando um cargo lista claramente uma competência ou descreve seu uso. Nas sugestões, 0 significa que o tempo é desconhecido, não que você não tem experiência. Revise os resultados antes de exportar.',
    linkedinTitle: 'Busque vagas remotas no LinkedIn',
    linkedinHelp: 'A busca usa apenas os cargos e a região remota selecionados. O LinkedIn só recebe esses termos quando você abre o link. Não é preciso usar um token do GitHub.',
    linkedinEmpty: 'Informe pelo menos um cargo válido para gerar o link de busca.', linkedinLink: 'Abrir LinkedIn para buscar vagas (nova aba)',
  },
  'es-MX': {
    suggestTitles: 'Sugerir más puestos', addTitle: 'Añadir', noTitleSuggestions: 'No hay puestos nuevos para estas habilidades y funciones.',
    eyebrow: 'AI Job Radar / Creación de perfil',
    privacy: 'Los documentos originales se procesan localmente en esta pestaña. El borrador opcional de Gemini solo envía el fragmento que revises y autorices. Puedes descargar los archivos revisados sin subirlos. Publicarlos en un repositorio privado de GitHub es opcional y requiere tu consentimiento. Ocultar datos no es anonimizar.',
    filePrompt: 'Elige o suelta un archivo', noFile: 'No se seleccionó ningún archivo', singleFile: 'Suelta un solo archivo a la vez en cada recuadro.',
    documentsBadge: 'Texto extraído', reviewBadge: 'Revisión confirmada', exportBadge: 'Listo para descargar',
    geminiSessionActive: 'Clave de Gemini disponible en esta pestaña.', clearGeminiKey: 'Borrar clave de Gemini',
    suggestionsHelp: 'La extracción rellena o actualiza las sugerencias del texto tratado sin reemplazar los puestos que ingresaste ni las habilidades que editaste. Las fechas pueden sugerir años completos cuando un puesto enumera claramente una habilidad o describe su uso. En las sugerencias, 0 significa que no se conoce la duración, no que te falte experiencia. Revisa los resultados antes de exportar.',
    linkedinTitle: 'Busca empleos remotos en LinkedIn',
    linkedinHelp: 'La búsqueda solo usa los puestos y la región remota que elegiste. LinkedIn recibe esos términos únicamente cuando abres el enlace. No necesitas un token de GitHub.',
    linkedinEmpty: 'Ingresa al menos un puesto válido para generar el enlace de búsqueda.', linkedinLink: 'Abrir LinkedIn para buscar empleos (pestaña nueva)',
  },
};

const strings = {
  'en-US': {
    title: 'Prepare your AI Job Radar profile',
    privacy: 'Original documents stay in this tab. You can download the reviewed files or explicitly publish them to your private GitHub repository. This page does not use Gemini. Redaction is not anonymization.',
    documents: '1. Choose documents', limits: 'PDF, Markdown, or plain text, up to 5 MiB each. PDF extraction reads up to 15 résumé pages or 40 Growth pages. Scanned PDFs without selectable text need a text version.',
    resume: 'Résumé (required)', growth: 'Growth document (optional)', extract: 'Extract and redact',
    reviewTitle: '2. Review and complete your profile', reviewHelp: 'Remove personal or confidential details that remain. Enter job titles separated by commas and enter each skill and its years on a separate line, for example Jira=3.',
    review: 'Redacted text to review', titles: 'Target job titles (required)', region: 'Remote region (blank means Worldwide)',
    skills: 'Skills and years (one skill=years per line)', channel: 'Notification channel', email: 'Email',
    exportTitle: '3. Confirm your review',
    reviewConfirmHelp: 'This confirmation is required to download or publish your files. Gemini and downloading the files are optional; you can publish directly after confirming your review.',
    confirm: 'I reviewed the text and profile settings and removed any details I do not want to share.',
    profile: 'Download user_profile.json', markdown: 'Download sanitized_resume.md',
    upload: 'For scheduled searches, upload only the reviewed files to the default branch of your own private GitHub copy. Never upload them to the public template. Configure Actions and notification secrets there.',
    running: 'Extracting text locally…', ready: 'Text is ready to review.', needFile: 'Choose a résumé first.',
    badFile: 'The file could not be read. Use a valid PDF, Markdown, or UTF-8 text file up to 5 MiB.',
    empty: 'No selectable text was found in a document. Try a text version or a PDF with selectable text.',
    timeout: 'PDF extraction timed out. Try a shorter PDF or a text version.',
    pages: 'The PDF is too long. Use up to 15 pages for a résumé or 40 for Growth.',
    textLimit: 'The PDF exceeds 512 KiB of extracted text. Try a shorter document.',
    scaled: 'Some text was omitted to fit the export limit. Check the preview and add anything important.',
    badSkills: 'Enter each skill once, with a nonnegative whole number of years, such as Jira=3.',
    needsReview: 'Enter at least one title and review nonempty text. The export can contain up to 256 KiB of text.',
    downloaded: 'The browser was asked to download the reviewed file.',
  },
  'pt-BR': {
    title: 'Prepare seu perfil do AI Job Radar',
    privacy: 'Os documentos originais ficam nesta aba. Você pode baixar os arquivos revisados ou optar por publicá-los no seu repositório privado do GitHub. Esta página não usa o Gemini. Ocultar dados não é anonimizar.',
    documents: '1. Escolha os documentos', limits: 'PDF, Markdown ou texto simples, até 5 MiB cada. A extração lê até 15 páginas do currículo ou 40 do Growth. PDFs digitalizados sem texto selecionável precisam de uma versão em texto.',
    resume: 'Currículo (obrigatório)', growth: 'Documento de Growth (opcional)', extract: 'Extrair texto e ocultar dados',
    reviewTitle: '2. Revise e complete seu perfil', reviewHelp: 'Remova dados pessoais ou confidenciais que ainda apareçam. Separe os cargos por vírgula e informe uma competência e seus anos por linha, por exemplo Jira=3.',
    review: 'Texto tratado para revisão', titles: 'Cargos-alvo (obrigatório)', region: 'Região remota (em branco: mundial)',
    skills: 'Competências e anos (uma por linha, no formato competência=anos)', channel: 'Canal de notificação', email: 'E-mail',
    exportTitle: '3. Confirme sua revisão',
    reviewConfirmHelp: 'Esta confirmação é obrigatória para baixar ou publicar seus arquivos. Usar o Gemini e baixar os arquivos são opcionais. Você pode publicar diretamente após confirmar a revisão.',
    confirm: 'Revisei o texto e as configurações do perfil e removi os dados que não quero compartilhar.',
    profile: 'Baixar user_profile.json', markdown: 'Baixar sanitized_resume.md',
    upload: 'Para buscas agendadas, envie apenas os arquivos revisados à branch padrão da sua própria cópia privada no GitHub. Nunca os envie ao template público. Configure o Actions e os secrets de notificação nessa cópia.',
    running: 'Extraindo texto no navegador…', ready: 'O texto está pronto para revisão.', needFile: 'Escolha o currículo primeiro.',
    badFile: 'Não foi possível ler o arquivo. Use um PDF, Markdown ou texto UTF-8 válido de até 5 MiB.',
    empty: 'Um documento não tem texto selecionável. Tente uma versão em texto ou um PDF com texto selecionável.',
    timeout: 'A extração do PDF demorou demais. Tente um PDF mais curto ou uma versão em texto.',
    pages: 'O PDF é longo demais. Use até 15 páginas para currículo ou 40 para Growth.',
    textLimit: 'O PDF excede 512 KiB de texto extraído. Tente um documento mais curto.',
    scaled: 'Parte do texto foi omitida para caber no limite de exportação. Confira a prévia e reponha o que for importante.',
    badSkills: 'Informe cada competência uma vez com um número inteiro de anos igual ou maior que zero, como Jira=3.',
    needsReview: 'Informe ao menos um cargo e revise um texto não vazio. A exportação aceita até 256 KiB de texto.',
    downloaded: 'O download do arquivo revisado foi solicitado ao navegador.',
  },
  'es-MX': {
    title: 'Prepara tu perfil de AI Job Radar',
    privacy: 'Los documentos originales permanecen en esta pestaña. Puedes descargar los archivos revisados o elegir publicarlos en tu repositorio privado de GitHub. Esta página no usa Gemini. Ocultar datos no es anonimizar.',
    documents: '1. Elige los documentos', limits: 'PDF, Markdown o texto simple, hasta 5 MiB cada uno. Se leen hasta 15 páginas del CV o 40 de Growth. Los PDF escaneados sin texto seleccionable requieren una versión de texto.',
    resume: 'CV (obligatorio)', growth: 'Documento de Growth (opcional)', extract: 'Extraer texto y ocultar datos',
    reviewTitle: '2. Revisa y completa tu perfil', reviewHelp: 'Elimina los datos personales o confidenciales restantes. Separa los puestos con comas e indica una habilidad y sus años por línea, por ejemplo Jira=3.',
    review: 'Texto tratado para revisar', titles: 'Puestos objetivo (obligatorio)', region: 'Región remota (en blanco: mundial)',
    skills: 'Habilidades y años (una por línea, en formato habilidad=años)', channel: 'Canal de notificación', email: 'Correo',
    exportTitle: '3. Confirma tu revisión',
    reviewConfirmHelp: 'Esta confirmación es obligatoria para descargar o publicar tus archivos. Usar Gemini y descargar los archivos es opcional. Puedes publicarlos directamente después de confirmar la revisión.',
    confirm: 'Revisé el texto y la configuración del perfil y eliminé los datos que no quiero compartir.',
    profile: 'Descargar user_profile.json', markdown: 'Descargar sanitized_resume.md',
    upload: 'Para programar búsquedas, sube solo los archivos revisados a la rama predeterminada de tu propia copia privada en GitHub. Nunca los subas a la plantilla pública. Configura Actions y los secretos de notificación en esa copia.',
    running: 'Extrayendo texto en el navegador…', ready: 'El texto está listo para revisar.', needFile: 'Primero elige tu CV.',
    badFile: 'No se pudo leer el archivo. Usa un PDF, Markdown o texto UTF-8 válido de hasta 5 MiB.',
    empty: 'Un documento no tiene texto seleccionable. Prueba una versión de texto o un PDF con texto seleccionable.',
    timeout: 'Se agotó el tiempo de extracción. Prueba un PDF más corto o una versión de texto.',
    pages: 'El PDF es demasiado largo. Usa hasta 15 páginas para el CV o 40 para Growth.',
    textLimit: 'El PDF supera los 512 KiB de texto extraído. Prueba un documento más corto.',
    scaled: 'Se omitió parte del texto para respetar el límite de exportación. Revisa la vista previa y agrega lo que sea importante.',
    badSkills: 'Indica cada habilidad una vez con un número entero de años igual o mayor que cero, como Jira=3.',
    needsReview: 'Indica al menos un puesto y revisa un texto no vacío. La exportación acepta hasta 256 KiB de texto.',
    downloaded: 'Se solicitó al navegador que descargue el archivo revisado.',
  },
};

const get = id => document.getElementById(id);
const encoder = new TextEncoder();
const MAX_FILE = 5 * 1024 * 1024;
const MAX_TEXT_CHARS = 60_000;
const MAX_EXPORT = 256 * 1024;
let revision = 0;
let pending = false;
let ready = false;
let status = '';
const fileInputs = ['resume', 'growth'];
const stepBadges = ['documents', 'review', 'export'];

const stepCopy = {
  'en-US': {
    stepNav: 'Setup steps', stepDocuments: '1. Documents', stepProfile: '2. Profile', stepSave: '3. Save', stepAlerts: '4. Alerts', stepScan: '5. First scan',
    manualProfile: 'Enter your profile manually', nextSave: 'Continue to review confirmation', nextAlerts: 'Continue to optional alerts', skipAlerts: 'Skip to the first scan',
    alertsHeading: '4. Alerts and audit (optional)', scanHeading: '5. First scan and next steps', noAlerts: 'None, use the job viewer',
    scanPrerequisite: 'Publish your reviewed profile first. Choose no alerts or save credentials for the selected channel to run the scan here.',
    openPrivateViewer: 'Open Private Job Viewer', everyTwoHours: 'Every 2 hours (12x daily)',
    fastScheduleHelp: 'Runs every two hours can use more Actions minutes and hit source rate limits. Check your account quota. This setting does not change the weekly Gemini audit.',
  },
  'pt-BR': {
    stepNav: 'Etapas da configuração', stepDocuments: '1. Documentos', stepProfile: '2. Perfil', stepSave: '3. Salvar', stepAlerts: '4. Alertas', stepScan: '5. Primeira busca',
    manualProfile: 'Preencher o perfil manualmente', nextSave: 'Continuar para confirmar a revisão', nextAlerts: 'Continuar para alertas opcionais', skipAlerts: 'Pular para a primeira busca',
    alertsHeading: '4. Alertas e auditoria (opcional)', scanHeading: '5. Primeira busca e próximos passos', noAlerts: 'Nenhum, usar o leitor de vagas',
    scanPrerequisite: 'Publique o perfil revisado primeiro. Escolha não receber alertas ou salve as credenciais do canal para executar a busca aqui.',
    openPrivateViewer: 'Abrir leitor privado de vagas', everyTwoHours: 'A cada 2 horas (12 vezes por dia)',
    fastScheduleHelp: 'Buscas a cada duas horas podem consumir mais minutos do Actions e atingir limites das fontes. Confira a franquia da sua conta. A configuração não altera a auditoria semanal do Gemini.',
  },
  'es-MX': {
    stepNav: 'Pasos de configuración', stepDocuments: '1. Documentos', stepProfile: '2. Perfil', stepSave: '3. Guardar', stepAlerts: '4. Alertas', stepScan: '5. Primera búsqueda',
    manualProfile: 'Completar el perfil manualmente', nextSave: 'Continuar para confirmar la revisión', nextAlerts: 'Continuar a las alertas opcionales', skipAlerts: 'Ir a la primera búsqueda',
    alertsHeading: '4. Alertas y auditoría (opcional)', scanHeading: '5. Primera búsqueda y próximos pasos', noAlerts: 'Ninguno, usar el lector de vacantes',
    scanPrerequisite: 'Publica primero el perfil revisado. Elige no recibir alertas o guarda las credenciales del canal para iniciar la búsqueda aquí.',
    openPrivateViewer: 'Abrir el lector privado de vacantes', everyTwoHours: 'Cada 2 horas (12 veces al día)',
    fastScheduleHelp: 'Buscar cada dos horas puede consumir más minutos de Actions y alcanzar los límites de las fuentes. Revisa la cuota de tu cuenta. Este ajuste no cambia la auditoría semanal de Gemini.',
  },
};
const scheduleCopy = {
  'en-US': {schedule: 'Scan frequency', onceDaily: 'Once daily', twiceDaily: 'Twice daily', fourDaily: 'Four times daily',
    utcOffset: 'Time zone (fixed UTC offset)', scheduleHelp: 'These settings are saved in your profile. The GitHub Actions schedule changes only if you opt in when publishing. Runs use fixed UTC times; daylight saving time is not applied.'},
  'pt-BR': {schedule: 'Frequência da busca', onceDaily: 'Uma vez por dia', twiceDaily: 'Duas vezes por dia', fourDaily: 'Quatro vezes por dia',
    utcOffset: 'Fuso horário (offset fixo em relação ao UTC)', scheduleHelp: 'Essas configurações são salvas no perfil. O agendamento do GitHub Actions só muda se você autorizar na publicação. Os horários são fixos em UTC e não seguem o horário de verão.'},
  'es-MX': {schedule: 'Frecuencia de búsqueda', onceDaily: 'Una vez al día', twiceDaily: 'Dos veces al día', fourDaily: 'Cuatro veces al día',
    utcOffset: 'Zona horaria (desfase fijo respecto a UTC)', scheduleHelp: 'Estos ajustes se guardan en tu perfil. La programación de GitHub Actions solo cambia si lo autorizas al publicar. Los horarios son fijos en UTC y no siguen el horario de verano.'},
};
const reviewCopy = {
  'en-US': {
    editReview: 'Edit text', highlightRedactions: 'Highlight redactions',
    reviewViews: 'Review text views', highlightHelp: 'The preview highlights redaction markers only. Check both views for sensitive details that may remain.',
    highlightEmpty: 'No text to preview.', metadataCount: 'Export metadata removed', redactionCount: 'Redaction markers', charCount: 'Characters',
  },
  'pt-BR': {
    editReview: 'Editar texto', highlightRedactions: 'Destacar dados ocultados',
    reviewViews: 'Modos de revisão do texto', highlightHelp: 'A prévia destaca apenas os marcadores de dados ocultados. Confira nos dois modos se ainda há dados sensíveis.',
    highlightEmpty: 'Nenhum texto para visualizar.', metadataCount: 'Metadados de exportação removidos', redactionCount: 'Marcadores de dados ocultados', charCount: 'Caracteres',
  },
  'es-MX': {
    editReview: 'Editar texto', highlightRedactions: 'Resaltar datos ocultos',
    reviewViews: 'Vistas de revisión del texto', highlightHelp: 'La vista previa solo resalta los marcadores de datos ocultos. Revisa ambas vistas por si aún quedan datos sensibles.',
    highlightEmpty: 'No hay texto para mostrar.', metadataCount: 'Metadatos de exportación eliminados', redactionCount: 'Marcadores de datos ocultos', charCount: 'Caracteres',
  },
};
const offsetSelect = get('utc-offset');
for (let quarter = -48; quarter <= 56; quarter += 1) {
  const minutes = Math.abs(quarter) * 15;
  const hour = String(Math.floor(minutes / 60)).padStart(2, '0');
  const minute = String(minutes % 60).padStart(2, '0');
  offsetSelect.add(new Option(`UTC${quarter < 0 ? '−' : '+'}${hour}:${minute}`, String(quarter / 4)));
}
offsetSelect.remove(0);
let offsetEdited = false;
offsetSelect.addEventListener('input', () => { offsetEdited = true; });

const navigationCopy = {
  'en-US': {
    backDocuments: 'Back to Documents', backProfile: 'Back to Profile', backSave: 'Back to Save', backAlerts: 'Back to Alerts',
    recalculateSuggestions: 'Recalculate skills from text', suggestionsUpdated: 'Suggestions updated. Review them before confirming again.',
    suggestionsUnchanged: 'No suggestions changed. Your entries were kept.',
    suggestionsHelp: 'Extraction suggests titles and skills. Select Recalculate skills from text to use the current reviewed text. Neither replaces your entered titles or edited skills. Dates can suggest whole years when a role lists or uses a skill. In suggestions, 0 means the duration is unknown. Review the results before exporting.',
  },
  'pt-BR': {
    backDocuments: 'Voltar para Documentos', backProfile: 'Voltar para Perfil', backSave: 'Voltar para Salvar', backAlerts: 'Voltar para Alertas',
    recalculateSuggestions: 'Recalcular sugestões', suggestionsUpdated: 'Sugestões atualizadas. Revise antes de confirmar novamente.',
    suggestionsUnchanged: 'Nenhuma sugestão mudou. Seus dados foram mantidos.',
    suggestionsHelp: 'A extração sugere cargos e competências. Selecione Recalcular sugestões para usar o texto atual da revisão. Nenhuma das ações substitui os cargos que você informou ou as competências que editou. As datas podem sugerir anos completos quando um cargo lista ou usa uma competência. Nas sugestões, 0 indica duração desconhecida. Revise os resultados antes de exportar.',
  },
  'es-MX': {
    backDocuments: 'Volver a Documentos', backProfile: 'Volver a Perfil', backSave: 'Volver a Guardar', backAlerts: 'Volver a Alertas',
    recalculateSuggestions: 'Recalcular sugerencias', suggestionsUpdated: 'Se actualizaron las sugerencias. Revísalas antes de volver a confirmar.',
    suggestionsUnchanged: 'No cambió ninguna sugerencia. Se conservaron tus datos.',
    suggestionsHelp: 'La extracción sugiere puestos y habilidades. Selecciona Recalcular sugerencias para usar el texto actual de la revisión. Ninguna de las acciones reemplaza los puestos que ingresaste ni las habilidades que editaste. Las fechas pueden sugerir años completos cuando un puesto enumera o usa una habilidad. En las sugerencias, 0 indica que no se conoce la duración. Revisa los resultados antes de exportar.',
  },
};

const filterCopy = {
  'en-US': {
    connectionsLabel: 'LinkedIn Connections.csv (optional)',
    connectionsHelp: 'In LinkedIn, open Settings & Privacy → Data privacy → Get a copy of your data → Connections. Request the archive, extract Connections.csv and select it here (CSV, up to 10 MiB). The browser processes it only in memory and discards contact names and emails. Your profile keeps only company names and counts for up to 150 companies, used to break ties between job matches. Review the counts before sharing.',
    clearConnections: 'Remove company counts', connectionsReading: 'Reading company counts locally…',
    connectionsReady: '{count} companies added to your profile.', connectionsEmpty: 'No eligible company names found.',
    connectionsCleared: 'Company counts removed.', connectionsSize: 'Connections.csv exceeds 10 MiB.',
    connectionsInvalid: 'Could not read the file. Choose an original LinkedIn Connections.csv in UTF-8.',
    advancedFilters: 'Advanced job filters', careerPreset: 'Career preset', autoResume: 'From résumé', supportSre: 'Support / SRE',
    softwareEng: 'Software engineering', cybersecurity: 'Cybersecurity', generalRemote: 'General remote',
    minFit: 'Minimum fit (%)', fitHelp: 'Fit helps prioritize jobs. It is not a universal ATS score or hiring guarantee.',
    maxAge: 'Maximum posting age (days)', minUsd: 'Minimum salary (USD)', minBrl: 'Minimum salary (BRL)',
    startHour: 'Earliest start hour (0 to 23)', endHour: 'Latest end hour (0 to 23)',
    hoursHelp: 'These are local availability limits, not the length of your shift.', seniorOnly: 'Senior roles only',
    badFilters: 'Check the advanced job filters. Use whole numbers within the allowed ranges.',
  },
  'pt-BR': {
    connectionsLabel: 'Connections.csv do LinkedIn (opcional)',
    connectionsHelp: 'No LinkedIn, abra Configurações e privacidade → Privacidade de dados → Obter uma cópia dos seus dados → Conexões. Solicite o arquivo, extraia o Connections.csv e selecione-o aqui (CSV de até 10 MiB). O navegador processa o arquivo apenas em memória e descarta nomes e e-mails dos contatos. O perfil guarda apenas os nomes e totais de até 150 empresas para desempatar vagas. Confira os totais antes de compartilhar.',
    clearConnections: 'Remover totais por empresa', connectionsReading: 'Contando conexões por empresa localmente…',
    connectionsReady: 'Total de empresas adicionadas ao perfil: {count}.', connectionsEmpty: 'Nenhum nome de empresa válido foi encontrado.',
    connectionsCleared: 'Totais por empresa removidos.', connectionsSize: 'O Connections.csv ultrapassa 10 MiB.',
    connectionsInvalid: 'Não foi possível ler o arquivo. Escolha um Connections.csv original do LinkedIn em UTF-8.',
    advancedFilters: 'Filtros avançados de vagas', careerPreset: 'Perfil de carreira', autoResume: 'A partir do currículo', supportSre: 'Suporte / SRE',
    softwareEng: 'Engenharia de software', cybersecurity: 'Segurança cibernética', generalRemote: 'Remoto geral',
    minFit: 'Compatibilidade mínima (%)', fitHelp: 'A compatibilidade ajuda a priorizar vagas. Não é uma pontuação universal de ATS nem garante contratação.',
    maxAge: 'Idade máxima do anúncio (dias)', minUsd: 'Salário mínimo (USD)', minBrl: 'Salário mínimo (BRL)',
    startHour: 'Horário mais cedo para iniciar (0 a 23)', endHour: 'Horário mais tarde para terminar (0 a 23)',
    hoursHelp: 'São limites de disponibilidade no horário local, não a duração do turno.', seniorOnly: 'Apenas vagas de nível sênior',
    badFilters: 'Verifique os filtros avançados de vagas. Use números inteiros dentro dos limites permitidos.',
  },
  'es-MX': {
    connectionsLabel: 'Connections.csv de LinkedIn (opcional)',
    connectionsHelp: 'En LinkedIn, abre Ajustes y privacidad → Privacidad de datos → Obtener una copia de tus datos → Contactos. Solicita el archivo, extrae Connections.csv y selecciónalo aquí (CSV de hasta 10 MiB). El navegador lo procesa solo en memoria y descarta los nombres y correos de los contactos. El perfil guarda solo los nombres y totales de hasta 150 empresas para desempatar vacantes. Revisa los totales antes de compartirlos.',
    clearConnections: 'Quitar totales por empresa', connectionsReading: 'Contando los contactos por empresa localmente…',
    connectionsReady: 'Total de empresas agregadas al perfil: {count}.', connectionsEmpty: 'No se encontraron nombres de empresas válidos.',
    connectionsCleared: 'Se quitaron los totales por empresa.', connectionsSize: 'Connections.csv supera los 10 MiB.',
    connectionsInvalid: 'No se pudo leer el archivo. Elige un Connections.csv original de LinkedIn en UTF-8.',
    advancedFilters: 'Filtros avanzados de empleo', careerPreset: 'Perfil profesional', autoResume: 'A partir del currículo', supportSre: 'Soporte / SRE',
    softwareEng: 'Ingeniería de software', cybersecurity: 'Ciberseguridad', generalRemote: 'Remoto general',
    minFit: 'Coincidencia mínima (%)', fitHelp: 'La coincidencia ayuda a priorizar vacantes. No es una puntuación universal de ATS ni garantiza la contratación.',
    maxAge: 'Antigüedad máxima de la publicación (días)', minUsd: 'Salario mínimo (USD)', minBrl: 'Salario mínimo (BRL)',
    startHour: 'Hora más temprana de inicio (0 a 23)', endHour: 'Hora más tardía de término (0 a 23)',
    hoursHelp: 'Son límites de disponibilidad en horario local, no la duración del turno.', seniorOnly: 'Solo puestos de nivel sénior',
    badFilters: 'Revisa los filtros avanzados de empleo. Usa números enteros dentro de los límites permitidos.',
  },
};

function copy() {
  const locale = get('locale').value;
  return {...strings[locale], ...interfaceCopy[locale], ...scheduleCopy[locale], ...reviewCopy[locale], ...stepCopy[locale], ...navigationCopy[locale], ...filterCopy[locale]};
}

const reviewTabs = [get('review-tab-edit'), get('review-tab-highlight')];
let reviewView = 0;
let metadataRemoved = 0;

/** Render only text and known redaction markers, never document HTML.\n * @param {HTMLElement} preview\n * @param {string} text\n * @returns {number}\n */
function renderReviewDocument(preview, text) {
  const fragment = document.createDocumentFragment();
  const paragraph = [];
  let count = 0;
  /** @param {'h3'|'p'} tag @param {string} block */
  function appendBlock(tag, block) {
    const node = document.createElement(tag);
    let last = 0;
    for (const match of redactionMarkers(block)) {
      const start = match.index;
      node.append(document.createTextNode(block.slice(last, start)));
      const mark = document.createElement('mark');
      mark.textContent = match[0];
      node.append(mark);
      last = start + match[0].length;
      count++;
    }
    node.append(document.createTextNode(block.slice(last)));
    fragment.append(node);
  }
  function flush() {
    if (paragraph.length) appendBlock('p', paragraph.join('\n'));
    paragraph.length = 0;
  }
  for (const line of text.split('\n')) {
    const heading = reviewHeading(line);
    if (heading !== null || !line.trim()) {
      flush();
      if (heading !== null) appendBlock('h3', heading);
    } else {
      paragraph.push(line);
    }
  }
  flush();
  preview.replaceChildren(fragment);
  return count;
}

function renderReview() {
  const locale = get('locale').value;
  const labels = reviewCopy[locale];
  const number = new Intl.NumberFormat(locale);
  const text = get('review').value;
  const preview = get('review-highlight-text');
  const count = reviewView === 1 ? renderReviewDocument(preview, text) : [...redactionMarkers(text)].length;
  if (reviewView !== 1) preview.replaceChildren();
  get('review-highlight-empty').hidden = Boolean(text.trim());
  // Count code points without allocating an array or double-counting surrogate pairs.
  const characters = text.length - (text.match(/[\u{10000}-\u{10ffff}]/gu)?.length ?? 0);
  get('review-metadata-count').textContent = `${labels.metadataCount}: ${number.format(metadataRemoved)}`;
  get('review-redaction-count').textContent = `${labels.redactionCount}: ${number.format(count)}`;
  get('review-char-count').textContent = `${labels.charCount}: ${number.format(characters)}`;
}

/** @param {number} index @param {boolean} focus */
function selectReviewTab(index, focus = false) {
  reviewView = index;
  reviewTabs.forEach((tab, position) => {
    const selected = index === position;
    tab.setAttribute('aria-selected', String(selected));
    tab.tabIndex = selected ? 0 : -1;
    get(tab.getAttribute('aria-controls')).hidden = !selected;
  });
  if (focus) reviewTabs[index].focus();
  renderReview();
}

reviewTabs.forEach((tab, index) => {
  tab.addEventListener('click', () => selectReviewTab(index));
  tab.addEventListener('keydown', event => {
    let next;
    switch (event.key) {
      case 'ArrowLeft':
      case 'ArrowRight': next = 1 - index; break;
      case 'Home': next = 0; break;
      case 'End': next = 1; break;
      default: return;
    }
    event.preventDefault();
    selectReviewTab(next, true);
  });
});

function clearReviewText() {
  metadataRemoved = 0;
  get('review').value = '';
  selectReviewTab(0);
}

function announce(key) {
  status = key;
  const tone = key === 'running' ? 'progress' : key === 'scaled' ? 'warning' :
    ['ready', 'downloaded', 'suggestionsUpdated'].includes(key) ? 'success' :
      key === 'suggestionsUnchanged' ? 'info' : 'error';
  renderStatusBanner(get('status'), key ? copy()[key] : '', tone);
}

function renderFile(id) {
  const locale = get('locale').value;
  const file = get(id).files[0];
  const info = get(`${id}-file`);
  const text = file
    ? `${file.name} (${new Intl.NumberFormat(locale, { style: 'unit', unit: 'byte' }).format(file.size)})`
    : interfaceCopy[locale].noFile;
  if (info.textContent !== text) info.textContent = text;
}

function renderSearch() {
  const {url} = buildLinkedInSearch(get('titles').value, get('region').value);
  const link = get('linkedin-search');
  if (url) link.href = url;
  else link.removeAttribute('href');
  link.hidden = !url;
  get('linkedin-empty').hidden = Boolean(url);
}

/** @type {('titles'|'skills')[]} */
const suggestionFields = ['titles', 'skills'];
/** @type {Map<'titles'|'skills', string>} */
const lastSuggestions = new Map();
/** @param {string} text Bounded text from the review editor or extraction. @returns {boolean} */
function useSuggestions(text) {
  const fields = suggestionFields.filter(id => {
    const value = get(id).value;
    return !value.trim() || value === lastSuggestions.get(id);
  });
  if (!fields.length) return false;
  const {titles, experienceYears} = suggestProfile(text);
  const values = {titles: titles.join(', '), skills: Object.entries(experienceYears).map(([skill, years]) => `${skill}=${years}`).join('\n')};
  let changed = false;
  for (const id of fields) {
    changed ||= get(id).value !== values[id];
    get(id).value = values[id];
    lastSuggestions.set(id, values[id]);
  }
  return changed;
}

/** @returns {boolean} */
function canRecalculateSuggestions() {
  const text = get('review').value;
  return !pending && text.length < MAX_EXPORT && Boolean(text.trim()) && encoder.encode(text).byteLength < MAX_EXPORT;
}

get('recalculate-suggestions').addEventListener('click', () => {
  if (!canRecalculateSuggestions()) return;
  if (useSuggestions(get('review').value)) {
    renderSearch();
    resetReview();
    announce('suggestionsUpdated');
  } else {
    announce('suggestionsUnchanged');
  }
});

for (const id of suggestionFields) get(id).addEventListener('input', () => {
  lastSuggestions.delete(id);
});

const stepIds = ['documents', 'profile-step', 'save-step', 'alerts-step', 'scan-step'];
const stepButtons = [...document.querySelectorAll('#setup-stepper [data-step]')];
let currentStep = 1;
function goToStep(step) {
  if (!Number.isInteger(step) || step < 1 || step > stepIds.length) return;
  currentStep = step;
  stepIds.forEach((id, index) => {
    const active = index === step - 1;
    get(id).hidden = !active;
    if (active) stepButtons[index].setAttribute('aria-current', 'step');
    else stepButtons[index].removeAttribute('aria-current');
  });
  const heading = get(stepIds[step - 1]).querySelector('h2');
  heading.tabIndex = -1;
  heading.focus();
}
for (const button of stepButtons) button.addEventListener('click', () => goToStep(Number(button.dataset.step)));
for (const button of document.querySelectorAll('[data-go]')) {
  button.addEventListener('click', () => goToStep(Number(button.dataset.go)));
}
get('manual-profile').addEventListener('click', () => goToStep(2));
get('review').addEventListener('input', () => {
  if (!pending) ready = Boolean(get('review').value.trim());
});

function updateButtons() {
  get('extract').disabled = pending;
  get('recalculate-suggestions').disabled = !canRecalculateSuggestions();
  get('documents').setAttribute('aria-busy', String(pending));
  get('profile-review').setAttribute('aria-busy', String(pending));
  const allowed = reviewed();
  get('download-profile').disabled = !allowed;
  get('download-resume').disabled = !allowed;
  const text = copy();
  const complete = [ready, allowed, allowed && Boolean(get('review').value.trim()) &&
    get('titles').value.split(',').some(title => title.trim())];
  stepBadges.forEach((id, index) => {
    const badge = get(`${id}-badge`);
    badge.textContent = text[`${id}Badge`];
    badge.hidden = !complete[index];
  });
  publication.render();
  gemini.render();
}

function render() {
  document.documentElement.lang = get('locale').value;
  if (!offsetEdited) offsetSelect.value = {'en-US': '-5', 'pt-BR': '-3', 'es-MX': '-6'}[get('locale').value];
  const text = copy();
  document.title = text.title;
  document.querySelectorAll('[data-t]').forEach(node => {
    if (Object.hasOwn(text, node.dataset.t)) node.textContent = text[node.dataset.t];
  });
  get('setup-stepper').setAttribute('aria-label', text.stepNav);
  fileInputs.forEach(renderFile);
  renderConnections();
  get('review-tabs').setAttribute('aria-label', text.reviewViews);
  renderReview();
  renderSearch();
  updateButtons();
  announce(status);
  renderStatusBanner(get('gemini-session-status'), text.geminiSessionActive, 'success');
}

/** @param {File} file @param {number} maxPages */
async function readFile(file, maxPages) {
  if (!file || file.size > MAX_FILE) throw new Error('badFile');
  const suffix = file.name.split('.').at(-1)?.toLowerCase();
  if (!['pdf', 'md', 'txt'].includes(suffix)) throw new Error('badFile');
  const buffer = await file.arrayBuffer();
  const isPdf = suffix === 'pdf';
  const text = isPdf ? await extractPdf(buffer, maxPages) : new TextDecoder('utf-8', { fatal: true }).decode(buffer);
  if (!text.trim()) throw new Error('empty');
  return prepareReviewText(text.replaceAll('\u0000', ''), isPdf, MAX_TEXT_CHARS);
}

async function extract() {
  const resume = get('resume').files[0];
  const growth = get('growth').files[0];
  if (!resume || pending) { if (!pending) announce('needFile'); return; }
  const action = ++revision;
  pending = true;
  ready = false;
  clearReviewText();
  resetReview();
  announce('running');
  try {
    const primary = await readFile(resume, 15);
    if (action !== revision) return;
    const extra = growth ? await readFile(growth, 40) : null;
    if (action !== revision) return;
    metadataRemoved = primary.metadataRemoved + (extra?.metadataRemoved ?? 0);
    if (!primary.text.trim()) {
      renderReview();
      throw new Error('empty');
    }
    const combined = extra?.text.trim() ? `${primary.text.trimEnd()}\n\n# Growth\n\n${extra.text.trimStart()}` : primary.text;
    const buffer = new Uint8Array(MAX_EXPORT - 1);
    const { read, written } = encoder.encodeInto(combined, buffer);
    const safeText = new TextDecoder().decode(buffer.subarray(0, written));
    get('review').value = safeText;
    useSuggestions(safeText);
    renderSearch();
    ready = true;
    announce(read < combined.length ? 'scaled' : 'ready');
    selectReviewTab(0);
    if (currentStep === 1) goToStep(2);
  } catch (error) {
    if (action !== revision) return;
    const key = error?.message;
    announce(({empty: 'empty', 'pdf-timeout': 'timeout', 'pdf-too-many-pages': 'pages',
      'pdf-text-too-large': 'textLimit'})[key] || 'badFile');
  } finally {
    pending = false;
    updateButtons();
  }
}

const filterInputs = ['career-preset', 'min-fit', 'max-age', 'min-usd', 'min-brl', 'start-hour', 'end-hour', 'senior-only'];
const connectionsInput = get('connections-file');
/** @type {Record<string, number>} */
let networkConnections = {};
let connectionsStatus = '';
let connectionsRevision = 0;

function renderConnections() {
  const locale = get('locale').value;
  const count = Object.keys(networkConnections).length;
  get('connections-status').textContent = connectionsStatus
    ? filterCopy[locale][connectionsStatus].replace('{count}', new Intl.NumberFormat(locale).format(count)) : '';
  const reading = connectionsStatus === 'connectionsReading';
  connectionsInput.setAttribute('aria-busy', String(reading));
  connectionsInput.setAttribute('aria-invalid', String(['connectionsInvalid', 'connectionsSize'].includes(connectionsStatus)));
  get('clear-connections').hidden = !count && !reading;
}

connectionsInput.addEventListener('change', async () => {
  const file = connectionsInput.files[0];
  const action = ++connectionsRevision;
  // Retain neither the raw selection nor its filename in the form or application state.
  connectionsInput.value = '';
  networkConnections = {};
  connectionsStatus = file ? 'connectionsReading' : '';
  resetReview();
  renderConnections();
  if (!file) return;
  try {
    const counts = await readConnectionsFile(file);
    if (action !== connectionsRevision) return;
    networkConnections = counts;
    connectionsStatus = Object.keys(counts).length ? 'connectionsReady' : 'connectionsEmpty';
  } catch (error) {
    if (action !== connectionsRevision) return;
    connectionsStatus = error?.message === 'connectionsSize' ? 'connectionsSize' : 'connectionsInvalid';
  }
  resetReview();
  renderConnections();
});

get('clear-connections').addEventListener('click', () => {
  connectionsRevision++;
  networkConnections = {};
  connectionsStatus = 'connectionsCleared';
  connectionsInput.focus();
  renderConnections();
  resetReview();
});

/** @returns {boolean} */
function validateAdvancedFilters() {
  const field = filterInputs.map(get).find(input => !input.validity.valid);
  if (!field) return true;
  goToStep(2);
  get('advanced-filters').open = true;
  field.reportValidity();
  field.focus();
  announce('badFilters');
  return false;
}

function reviewed() {
  return ready && !pending && connectionsStatus !== 'connectionsReading' && get('confirmed').checked;
}

function files() {
  if (!reviewed()) return null;
  const text = get('review').value.trim();
  if (!text || encoder.encode(text).byteLength >= MAX_EXPORT || !get('titles').value.split(',').some(t => t.trim())) {
    announce('needsReview');
    return;
  }
  if (!validateAdvancedFilters()) return null;
  let profile;
  try {
    profile = makeProfile({ titles: get('titles').value, region: get('region').value, language: get('locale').value,
      skills: get('skills').value, channel: get('channel').value,
      schedule: get('schedule').value, utcOffset: Number(offsetSelect.value), careerPreset: get('career-preset').value,
      minFitPercent: get('min-fit').valueAsNumber, maxJobAgeDays: get('max-age').valueAsNumber,
      minSalaryUsd: get('min-usd').valueAsNumber, minSalaryBrl: get('min-brl').valueAsNumber,
      startHour: get('start-hour').valueAsNumber, endHour: get('end-hour').valueAsNumber,
      seniorOnly: get('senior-only').checked, networkConnections });
  } catch (error) {
    announce(error?.message === 'badFilters' ? 'badFilters' : 'badSkills');
    return;
  }
  return {profile: `${JSON.stringify(profile, null, 2)}\n`, resume: `${text}\n`};
}

function download(kind) {
  const snapshot = files();
  if (!snapshot) return;
  const isProfile = kind === 'profile';
  const content = isProfile ? snapshot.profile : snapshot.resume;
  const blob = new Blob([content], { type: isProfile ? 'application/json' : 'text/markdown;charset=utf-8' });
  const href = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = href;
  anchor.download = isProfile ? 'user_profile.json' : 'sanitized_resume.md';
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(href), 1000);
  announce('downloaded');
}

function resetReview() {
  get('confirmed').checked = false;
  publication.reset();
  gemini.reset();
  get('title-suggestions').replaceChildren();
  get('title-suggestion-status').textContent = '';
  announce('');
  updateButtons();
}

let demoMode = false;

function renderDemoUi() {
  const dc = DEMO_COPY[get('locale').value] ?? DEMO_COPY['en-US'];
  const privacyEl = get('profile-privacy-microcopy');
  if (privacyEl) privacyEl.textContent = dc.privacyMicrocopy;
  const startBtn = get('start-demo');
  if (startBtn) startBtn.textContent = dc.tryDemo;
  const banner = get('demo-banner');
  if (!banner) return;
  banner.hidden = !demoMode;
  banner.setAttribute('aria-label', dc.regionLabel);
  const bannerText = get('demo-banner-text');
  if (bannerText) bannerText.textContent = dc.banner;
  const exitBtn = get('exit-demo');
  if (exitBtn) exitBtn.textContent = dc.exit;
}

function enterDemoMode() {
  demoMode = true;
  get('titles').value = DEMO_PROFILE.titles;
  get('skills').value = DEMO_PROFILE.skills;
  get('region').value = DEMO_PROFILE.region;
  if (get('min-usd')) get('min-usd').value = DEMO_PROFILE.salary;
  get('review').value = DEMO_PROFILE.review;
  ready = true;
  renderSearch();
  renderReview();
  renderDemoUi();
  updateButtons();
  goToStep(2);
}

function exitDemoMode() {
  demoMode = false;
  clearDemoQueryParam();
  get('titles').value = '';
  get('skills').value = '';
  get('region').value = '';
  if (get('min-usd')) get('min-usd').value = '';
  ready = false;
  clearReviewText();
  renderSearch();
  renderReview();
  resetReview();
  renderDemoUi();
  goToStep(1);
}

// Keep the same preference key and values as the standalone setup guide.
get('locale').value = resolveInitialLocale();
get('locale').addEventListener('change', () => {
  saveLocalePreference(get('locale').value);
  resetReview();
  render();
  renderDemoUi();
});
get('start-demo')?.addEventListener('click', enterDemoMode);
get('exit-demo')?.addEventListener('click', exitDemoMode);
for (const id of fileInputs) {
  const input = get(id);
  const zone = get(`${id}-drop`);
  input.addEventListener('change', () => {
    revision++;
    ready = false;
    clearReviewText();
    renderFile(id);
    resetReview();
  });
  zone.addEventListener('dragover', event => {
    if (!event.dataTransfer?.types.includes('Files')) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = 'copy';
    zone.classList.add('is-dragging');
  });
  zone.addEventListener('dragleave', event => {
    if (!zone.contains(event.relatedTarget)) zone.classList.remove('is-dragging');
  });
  zone.addEventListener('drop', event => {
    event.preventDefault();
    zone.classList.remove('is-dragging');
    const files = event.dataTransfer?.files;
    if (!files?.length) return;
    if (files.length !== 1) { announce('singleFile'); return; }
    input.files = files;
    input.dispatchEvent(new Event('change', {bubbles: true}));
  });
}
get('channel').addEventListener('input', () => {
  if (!publication.changeChannel()) resetReview();
});
function showRoleTitles(candidates, focus = false) {
  const field = get('titles');
  const list = get('title-suggestions');
  const titles = newRoleTitles(candidates, field.value);
  list.replaceChildren();
  get('title-suggestion-status').textContent = titles.length ? '' : copy().noTitleSuggestions;
  for (const title of titles) {
    const chip = document.createElement('button');
    chip.type = 'button';
    chip.textContent = `+ ${copy().addTitle} ${title}`;
    chip.addEventListener('click', () => {
      if (!newRoleTitles([title], field.value).length) return;
      const value = [field.value.trim().replace(/,+$/u, ''), title].filter(Boolean).join(', ');
      if (value.length > field.maxLength) return;
      field.value = value;
      field.dispatchEvent(new Event('input', {bubbles: true}));
      get('suggest-titles').focus();
    });
    list.append(chip);
  }
  if (focus) (list.firstElementChild ?? get('suggest-titles')).focus();
}
get('suggest-titles').addEventListener('click', () => {
  const skills = get('skills').value.split('\n').map(entry => entry.split('=')[0].trim());
  showRoleTitles(suggestAdjacentTitles(skills, get('titles').value));
});
for (const id of ['review', 'titles', 'region', 'skills', 'schedule', 'utc-offset', ...filterInputs]) get(id).addEventListener('input', () => {
  if (id === 'titles' || id === 'region') renderSearch();
  if (id === 'review') renderReview();
  resetReview();
});
// Same-tab session credential state via sessionStorage (never localStorage or URLs).
const geminiSession = {
  get: () => getSessionKey('gemini'),
  set(value) {
    const cleaned = typeof value === 'string' ? value.trim() : '';
    if (cleaned) setSessionKey('gemini', cleaned);
    else clearSessionKey('gemini');
    get('gemini-session').hidden = !getSessionKey('gemini');
    publication.resetGeminiOptIn();
  },
};
const publication = setupPublication({get, reviewed, files, geminiSession});
const gemini = setupGemini({
  get, session: geminiSession,
  suggestTitles: titles => showRoleTitles(titles, true),
  available: () => ready && !pending,
  adopt(text) {
    get('review').value = text;
    resetReview();
    useSuggestions(text);
    renderSearch();
    renderReview();
  },
});
function clearGemini() {
  geminiSession.set('');
  gemini.reset();
}
function clearSession() {
  clearAllSessionKeys();
  clearGemini();
  publication.clearSession();
}
function clearVolatile() {
  gemini.reset();
  publication.reset();
}
get('clear-gemini-key').addEventListener('click', () => {
  clearGemini();
  const key = get('gemini-key');
  (key.disabled ? get('gemini').querySelector('summary') : key).focus();
});
for (const id of ['clear-session-tokens', 'clear-secrets-session', 'clear-scan-session']) {
  get(id).addEventListener('click', () => {
    clearSession();
    if (id !== 'clear-session-tokens') get('github-token').focus();
  });
}
window.addEventListener('pagehide', clearVolatile);
window.addEventListener('beforeunload', clearVolatile);
get('confirmed').addEventListener('change', () => { publication.reset(); updateButtons(); });
get('extract').addEventListener('click', extract);
get('download-profile').addEventListener('click', () => download('profile'));
get('download-resume').addEventListener('click', () => download('markdown'));
get('gemini-session').hidden = !getSessionKey('gemini');
render();
updateButtons();
renderDemoUi();
if (isDemoRequested()) enterDemoMode();
