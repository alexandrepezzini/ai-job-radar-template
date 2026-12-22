import {clearAllSessionKeys, clearSessionKey, getSessionKey, setSessionKey} from './session-keys.mjs';
import {renderStatusBanner} from './status-banner.mjs';
import {resolveInitialLocale, saveLocalePreference} from './locale-pref.mjs';
import {
  DEMO_COPY, buildDemoAuditSnapshot, buildDemoJobsSnapshot, clearDemoQueryParam, isDemoRequested,
} from './demo-data.mjs';

const UPSTREAM = 'alexandrepezzini/ai-job-radar-template';
const API = 'https://api.github.com';
const DAY = 86_400_000;

// UI strings only. Source names, diagnostics and job descriptions are artifact data.
const strings = {
  'en-US': {
    tailorAts: 'Tailor résumé for ATS', simulateInterview: 'Simulate interview', apply: 'Apply / View job',
    eyebrow: 'AI Job Radar / Jobs & audit',
    title: 'AI Job Radar: Private viewer',
    subtitle: 'Review your private job matches and weekly audit snapshots directly in this browser tab.',
    partialResults: 'Some private results could not be loaded. See the Jobs and Audit tabs for details.', partialSources: 'Some sources returned partial results or were unavailable.',
    access: 'Open your private repository', repo: 'GitHub repository URL or owner/repo', token: 'Read-only GitHub token',
    tokenHelp: 'Use a short-lived, fine-grained GitHub token scoped to only this private repository, with Contents: Read-only and Metadata: Read-only. No write permission is needed.',
    privacy: 'Your token stays in this tab’s session storage across pages until you click Clear or close the tab, and is never saved to localStorage. Loading sends the token only to GitHub’s API.',
    tokenSessionActive: 'GitHub token is saved for this tab until you clear it or close the tab.',
    clearToken: 'Clear GitHub token',
    tokenCleared: 'GitHub token cleared from this session.',
    load: 'Load private results', clear: 'Clear session', cleared: 'Session cleared.', resultTabs: 'Private results', jobs: 'Jobs', audit: 'Audit',
    fitHelp: 'Fit is only a triage heuristic for prioritizing roles. It is not an ATS score or a hiring guarantee.',
    filters: 'Filter and sort jobs', search: 'Search jobs or companies', source: 'Source', anySource: 'Any source',
    location: 'Location', anyLocation: 'Any location', found: 'Found date (UTC)', all: 'All dates', days3: 'Past 3 days',
    days7: 'Past 7 days', days15: 'Past 15 days', sort: 'Sort by', newest: 'Most recently found', highest: 'Highest fit',
    noSession: 'Load your private results to begin.', loading: 'Checking repository and loading private results…',
    invalidRepo: 'Enter a valid GitHub repository URL or owner/repo.', template: 'The public template is not supported. Use your private copy.',
    invalidToken: 'Enter a valid read-only GitHub token.', privateRequired: 'GitHub did not verify this as the requested private repository.',
    repoMissing: 'Repository not found or inaccessible. Check the name and token access.',
    failed: 'Could not load this data. Check your connection and token access, then try again.',
    invalidData: 'This data uses an unsupported or invalid format.', missing: 'This file has not been published yet or is not accessible.',
    auditMissing: "The audit file is missing or inaccessible. When enabled, Weekly Funnel Audit & ATS Discovery is scheduled for Sunday at 11:30 UTC. You can also run it manually from Actions on your private repository’s default branch.",
    diagnostics: "Scan diagnostics & skill gaps",
    unique: "Unique postings", passed_age: "Passed age limit",
    passed_mandatory: "Passed mandatory filters", met_threshold: "Met fit threshold",
    top_rejections: "Top mandatory rejection reasons", top_demanded_skills: "Top demanded skills",
    top_skill_gaps: "Top skill gaps",
    role_scope: "Outside target role scope", excluded_title: "Excluded job title",
    technical_anchors: "Missing domain technical anchors", blocked_location: "Blocked location",
    visa: "Visa or citizenship restriction", hybrid: "Hybrid or on-site",
    remote_indicator: "No explicit remote indicator", remote_region: "Outside allowed remote regions",
    availability: "Outside availability window", other: "Other mandatory filter",
    matchesMissing: 'No matches file yet, or it is not accessible. Run Job Monitor at least once on the default branch of your private repository, then reload.',
    complete: 'Finished loading private results.', noJobs: 'No jobs in the latest snapshot.', noFilter: 'No jobs match these filters.',
    count: '{shown} of {total} jobs shown.', auditReady: 'Audit loaded.', generated: 'Snapshot generated (UTC)', foundOn: 'Found',
    fit: 'Fit', salary: 'Salary', sources: 'Source health', status: 'Status', details: 'Detail mode', fetched: 'Fetched', matched: 'Matched',
    skills: 'Skill candidates', skill: 'Skill', none: 'No entries.', newTab: 'opens in a new tab', disclosed: 'Listed company',
    undisclosed_staffing: 'End employer may be undisclosed', glassdoor: 'Learn more about the company (Glassdoor)',
    companySearch: 'Learn more about the company (search)', connections: 'LinkedIn connections',
    matchedSkill: 'Matched skill', missingSkill: 'Missing skill',
  },
  'pt-BR': {
    tailorAts: 'Adaptar currículo para ATS', simulateInterview: 'Simular entrevista', apply: 'Candidatar-se / Ver vaga',
    eyebrow: 'AI Job Radar / Vagas e auditoria',
    title: 'AI Job Radar: Visualizador privado',
    subtitle: 'Revise suas vagas compatíveis e os registros de auditoria semanal diretamente nesta aba do navegador.',
    partialResults: 'Não foi possível carregar todos os resultados privados. Veja os detalhes nas abas Vagas e Auditoria.', partialSources: 'Algumas fontes retornaram resultados parciais ou estavam indisponíveis.',
    access: 'Abra seu repositório privado', repo: 'URL do repositório GitHub ou proprietário/repositório', token: 'Token do GitHub somente para leitura',
    tokenHelp: 'Use um token de acesso granular e curta duração, restrito a este repositório privado, com Contents e Metadata somente para leitura. Não é preciso dar permissão de escrita.',
    privacy: 'Seu token permanece no armazenamento de sessão desta aba entre páginas até você clicar em Limpar ou fechar a aba, e nunca é salvo no localStorage. Ao carregar, o token é enviado apenas à API do GitHub.',
    tokenSessionActive: 'O token do GitHub está salvo nesta aba até você limpá-lo ou fechar a aba.',
    clearToken: 'Limpar token do GitHub',
    tokenCleared: 'Token do GitHub removido desta sessão.',
    load: 'Carregar resultados privados', clear: 'Limpar sessão', cleared: 'Sessão limpa.', resultTabs: 'Resultados privados', jobs: 'Vagas', audit: 'Auditoria',
    fitHelp: 'A compatibilidade é apenas uma estimativa para priorizar vagas. Não é uma pontuação de ATS nem uma garantia de contratação.',
    filters: 'Filtrar e ordenar vagas', search: 'Buscar vagas ou empresas', source: 'Fonte', anySource: 'Qualquer fonte',
    location: 'Localização', anyLocation: 'Qualquer localização', found: 'Data em que foi encontrada (UTC)', all: 'Todas as datas', days3: 'Últimos 3 dias',
    days7: 'Últimos 7 dias', days15: 'Últimos 15 dias', sort: 'Ordenar por', newest: 'Encontradas mais recentemente', highest: 'Maior compatibilidade',
    noSession: 'Carregue seus resultados privados para começar.', loading: 'Verificando o repositório e carregando os resultados privados…',
    invalidRepo: 'Informe uma URL válida do GitHub ou proprietário/repositório.', template: 'O modelo público não é compatível. Use sua cópia privada.',
    invalidToken: 'Informe um token válido do GitHub somente para leitura.', privateRequired: 'O GitHub não confirmou que este é o repositório privado solicitado.',
    repoMissing: 'Repositório não encontrado ou inacessível. Confira o nome e as permissões do token.',
    failed: 'Não foi possível carregar estes dados. Confira a conexão e o acesso do token e tente novamente.',
    invalidData: 'Estes dados estão em um formato inválido ou incompatível.', missing: 'Este arquivo ainda não foi publicado ou não está acessível.',
    auditMissing: "O arquivo de auditoria ainda não existe ou não está acessível. Quando ativada, a auditoria semanal está agendada para domingo às 11:30 UTC. Você também pode executá-la manualmente em Actions na branch padrão do repositório privado.",
    diagnostics: "Diagnóstico da busca e lacunas de habilidades",
    unique: "Vagas únicas", passed_age: "Dentro do limite de idade",
    passed_mandatory: "Passaram pelos filtros obrigatórios", met_threshold: "Atingiram o mínimo de compatibilidade",
    top_rejections: "Principais motivos de rejeição", top_demanded_skills: "Habilidades mais solicitadas",
    top_skill_gaps: "Principais lacunas de habilidades",
    role_scope: "Fora do escopo de cargos-alvo", excluded_title: "Título da vaga excluído",
    technical_anchors: "Sem termos técnicos da área", blocked_location: "Localização bloqueada",
    visa: "Restrição de visto ou cidadania", hybrid: "Híbrido ou presencial",
    remote_indicator: "Sem indicação explícita de trabalho remoto", remote_region: "Fora das regiões remotas permitidas",
    availability: "Fora do horário disponível", other: "Outro filtro obrigatório",
    matchesMissing: 'O arquivo de vagas ainda não existe ou não está acessível. Execute Job Monitor pelo menos uma vez na branch padrão do seu repositório privado e recarregue.',
    complete: 'Carregamento dos resultados privados concluído.', noJobs: 'Não há vagas no registro mais recente.', noFilter: 'Nenhuma vaga corresponde aos filtros.',
    count: '{shown} de {total} vagas exibidas.', auditReady: 'Auditoria carregada.', generated: 'Registro gerado em (UTC)', foundOn: 'Encontrada',
    fit: 'Compatibilidade', salary: 'Salário', sources: 'Estado das fontes', status: 'Status', details: 'Nível de detalhes', fetched: 'Coletadas', matched: 'Correspondências',
    skills: 'Habilidades sugeridas', skill: 'Habilidade', none: 'Nenhum registro.', newTab: 'abre em uma nova aba', disclosed: 'Empresa anunciada',
    undisclosed_staffing: 'O empregador final pode não ter sido divulgado', glassdoor: 'Saiba mais sobre a empresa (Glassdoor)',
    companySearch: 'Saiba mais sobre a empresa (pesquisa)', connections: 'Conexões no LinkedIn',
    matchedSkill: 'Habilidade compatível', missingSkill: 'Habilidade faltante',
  },
  'es-MX': {
    tailorAts: 'Adaptar currículum para ATS', simulateInterview: 'Simular entrevista', apply: 'Postularse / Ver vacante',
    eyebrow: 'AI Job Radar / Vacantes y auditoría',
    title: 'AI Job Radar: Visor privado',
    subtitle: 'Revisa tus vacantes compatibles y los registros de auditoría semanal directamente en esta pestaña del navegador.',
    partialResults: 'No se pudieron cargar todos los resultados privados. Consulta las pestañas Vacantes y Auditoría para ver los detalles.', partialSources: 'Algunas fuentes devolvieron resultados parciales o no estaban disponibles.',
    access: 'Abre tu repositorio privado', repo: 'URL del repositorio de GitHub o propietario/repositorio', token: 'Token de GitHub de solo lectura',
    tokenHelp: 'Usa un token de acceso granular de corta duración, limitado a este repositorio privado, con Contents y Metadata de solo lectura. No se necesitan permisos de escritura.',
    privacy: 'Tu token permanece en el almacenamiento de sesión de esta pestaña entre páginas hasta que hagas clic en Borrar o cierres la pestaña, y nunca se guarda en localStorage. Al cargar, el token solo se envía a la API de GitHub.',
    tokenSessionActive: 'El token de GitHub está guardado en esta pestaña hasta que lo borres o cierres la pestaña.',
    clearToken: 'Borrar token de GitHub',
    tokenCleared: 'Se borró el token de GitHub de esta sesión.',
    load: 'Cargar resultados privados', clear: 'Borrar sesión', cleared: 'Sesión borrada.', resultTabs: 'Resultados privados', jobs: 'Vacantes', audit: 'Auditoría',
    fitHelp: 'La compatibilidad solo es una estimación para priorizar vacantes. No es una puntuación de ATS ni una garantía de contratación.',
    filters: 'Filtrar y ordenar vacantes', search: 'Buscar vacantes o empresas', source: 'Fuente', anySource: 'Cualquier fuente',
    location: 'Ubicación', anyLocation: 'Cualquier ubicación', found: 'Fecha de hallazgo (UTC)', all: 'Todas las fechas', days3: 'Últimos 3 días',
    days7: 'Últimos 7 días', days15: 'Últimos 15 días', sort: 'Ordenar por', newest: 'Encontradas más recientemente', highest: 'Mayor compatibilidad',
    noSession: 'Carga tus resultados privados para empezar.', loading: 'Verificando el repositorio y cargando los resultados privados…',
    invalidRepo: 'Ingresa una URL válida de GitHub o propietario/repositorio.', template: 'No se admite la plantilla pública. Usa tu copia privada.',
    invalidToken: 'Ingresa un token válido de GitHub de solo lectura.', privateRequired: 'GitHub no confirmó que este sea el repositorio privado solicitado.',
    repoMissing: 'No se encontró el repositorio o no es accesible. Verifica el nombre y el acceso del token.',
    failed: 'No se pudieron cargar estos datos. Verifica la conexión y el acceso del token e inténtalo de nuevo.',
    invalidData: 'Estos datos tienen un formato inválido o incompatible.', missing: 'Este archivo aún no se publica o no es accesible.',
    auditMissing: "El archivo de auditoría todavía no existe o no está disponible. Cuando está habilitada, la auditoría semanal se programa para el domingo a las 11:30 UTC. También puedes ejecutarla manualmente desde Actions en la rama predeterminada del repositorio privado.",
    diagnostics: "Diagnóstico de búsqueda y brechas de habilidades",
    unique: "Vacantes únicas", passed_age: "Dentro del límite de antigüedad",
    passed_mandatory: "Pasaron los filtros obligatorios", met_threshold: "Alcanzaron el mínimo de compatibilidad",
    top_rejections: "Principales motivos de rechazo", top_demanded_skills: "Habilidades más solicitadas",
    top_skill_gaps: "Principales brechas de habilidades",
    role_scope: "Fuera del alcance de puestos objetivo", excluded_title: "Título de vacante excluido",
    technical_anchors: "Sin términos técnicos del área", blocked_location: "Ubicación bloqueada",
    visa: "Restricción de visa o ciudadanía", hybrid: "Híbrido o presencial",
    remote_indicator: "Sin indicación explícita de trabajo remoto", remote_region: "Fuera de las regiones remotas permitidas",
    availability: "Fuera del horario disponible", other: "Otro filtro obligatorio",
    matchesMissing: 'El archivo de vacantes no existe todavía o no es accesible. Ejecuta Job Monitor al menos una vez en la rama predeterminada de tu repositorio privado y vuelve a cargar.',
    complete: 'Terminó la carga de los resultados privados.', noJobs: 'No hay vacantes en el registro más reciente.', noFilter: 'Ninguna vacante coincide con los filtros.',
    count: '{shown} de {total} vacantes visibles.', auditReady: 'Auditoría cargada.', generated: 'Registro generado (UTC)', foundOn: 'Encontrada',
    fit: 'Compatibilidad', salary: 'Sueldo', sources: 'Estado de las fuentes', status: 'Estado', details: 'Nivel de detalle', fetched: 'Recopiladas', matched: 'Coincidencias',
    skills: 'Habilidades sugeridas', skill: 'Habilidad', none: 'Sin registros.', newTab: 'abre en una pestaña nueva', disclosed: 'Empresa anunciada',
    undisclosed_staffing: 'Es posible que no se indique el empleador final', glassdoor: 'Conoce más sobre la empresa (Glassdoor)',
    companySearch: 'Conoce más sobre la empresa (búsqueda)', connections: 'Contactos de LinkedIn',
    matchedSkill: 'Habilidad compatible', missingSkill: 'Habilidad faltante',
  },
};

const healthLabels = {
  'en-US': {complete: 'Complete', partial: 'Partial', unavailable: 'Unavailable', description: 'Description',
    title_location_only: 'Title and location only'},
  'pt-BR': {complete: 'Completa', partial: 'Parcial', unavailable: 'Indisponível', description: 'Descrição',
    title_location_only: 'Somente título e localização'},
  'es-MX': {complete: 'Completa', partial: 'Parcial', unavailable: 'No disponible', description: 'Descripción',
    title_location_only: 'Solo título y ubicación'},
};

class ViewerError extends Error {}

function repositoryName(raw) {
  const input = raw.trim();
  const url = /^https:\/\/github\.com\/([^/]+\/[^/]+)\/?$/i.exec(input);
  const name = url ? url[1].replace(/\.git$/i, '') : input;
  if (!/^[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?\/[a-z0-9_.-]{1,100}$/i.test(name) ||
      ['.', '..'].includes(name.split('/')[1])) throw new ViewerError('invalidRepo');
  if (name.replace(/\.git$/i, '').toLowerCase() === UPSTREAM) throw new ViewerError('template');
  return name;
}

function fields(value) {
  if (value === null || typeof value !== 'object' || Array.isArray(value)) throw new ViewerError('invalidData');
  return value;
}

function text(value, max, empty = false) {
  if (typeof value !== 'string' || value.length > max || (!empty && !value.trim()) ||
      /[\u0000-\u001f\u007f-\u009f]/u.test(value)) {
    throw new ViewerError('invalidData');
  }
  return value;
}

function rows(value, max, parse) {
  if (!Array.isArray(value) || value.length > max) throw new ViewerError('invalidData');
  return value.map(item => parse(fields(item)));
}

function utc(value) {
  const stamp = text(value, 40);
  const parts = /^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.\d{1,6})?(?:Z|\+00:00)$/.exec(stamp);
  const ms = Date.parse(stamp);
  if (!parts || !Number.isFinite(ms) || new Date(ms).toISOString().slice(0, 19) !== parts[1]) {
    throw new ViewerError('invalidData');
  }
  return ms;
}

function jobURL(value) {
  const raw = text(value, 2048);
  if (!/^https:\/\/[^/]/i.test(raw) || /[\\\s]|%(?:0[0-9a-f]|1[0-9a-f]|7f|5c)/iu.test(raw)) {
    throw new ViewerError('invalidData');
  }
  let url;
  try { url = new URL(raw); } catch { throw new ViewerError('invalidData'); }
  if (url.protocol !== 'https:' || /^(?:https:\/\/)[^/?#]*@/i.test(raw) || url.username || url.password || url.port ||
      /^\/(?:\/|%2f)/i.test(url.pathname) ||
      !/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*$/i.test(url.hostname) ||
      /\.(?:local|localhost|internal|localdomain|home\.arpa)$/i.test(url.hostname)) throw new ViewerError('invalidData');
  // The producer omits tracking parameters; never forward unexpected ones.
  url.search = '';
  url.hash = '';
  return url.href;
}

// Exact employer IDs, kept in sync with glassdoor_registry.py by a regression test.
const glassdoorEmployers = new Map(Object.entries({
  atlassian: '115699', datadog: '762009', gitlab: '1296544', crowdstrike: '795976',
  cloudflare: '430862', stripe: '671932', elastic: '751551', okta: '444756',
  splunk: '117313', 'palo alto networks': '115142',
}));
function companyDisclosure(company) {
  const name = company.trim().toLowerCase().replace(/\s+/gu, ' ').replace(/,? (?:inc|llc|ltd|corp|ltda)\.?$/u, '');
  return ['', 'toptal', 'crossover', 'crossover for work', 'wwr', 'remotive', 'himalayas',
    'confidential', 'undisclosed', 'unknown', 'confidencial'].includes(name) ? 'undisclosed_staffing' : 'disclosed';
}

function glassdoorURL(value, company) {
  if (typeof value !== 'string' || value.length > 512) return null;
  const path = /^https:\/\/glassdoor\.(?:com|com\.br)\/(?:Overview\/Working-at|Vis%C3%A3o-geral\/Trabalhar-na)-([A-Za-z0-9-]+)-EI_IE([1-9][0-9]*)\.[0-9]+,[0-9]+\.htm/u;
  const match = path.exec(value);
  if (match?.[0] !== value) return null;
  const normalized = name => name.toLowerCase().replace(/-+/gu, ' ').trim().replace(/\s+/gu, ' ')
    .replace(/,? (?:inc\.?|llc|ltd\.?|corp\.?|s\.?a\.?|ltda\.?)$/u, '');
  const name = normalized(company);
  const id = glassdoorEmployers.get(name);
  // Unknown employers come from the private snapshot; also check their canonical slug here.
  return name && name === normalized(match[1]) && (!id || match[2] === id) ? value : null;
}

function companySearchURL(company) {
  if (typeof company !== 'string') return null;
  const cleaned = company.replace(/[\x00-\x1f\x7f-\x9f<>"']/gu, ' ').replace(/\s+/gu, ' ').trim().slice(0, 120).trim();
  if (!cleaned || companyDisclosure(cleaned) !== 'disclosed') return null;
  const url = new URL('https://www.google.com/search');
  url.searchParams.set('q', `${cleaned} company reviews`);
  return url.href;
}

function count(value) {
  if (!Number.isSafeInteger(value) || value < 0) throw new ViewerError('invalidData');
  return value;
}

const funnelStages = ['fetched', 'unique', 'passed_age', 'passed_mandatory', 'met_threshold'];
const diagnosticGroups = ['top_rejections', 'top_demanded_skills', 'top_skill_gaps'];
const rejectionCodes = new Set(['role_scope', 'excluded_title', 'technical_anchors', 'blocked_location',
  'visa', 'hybrid', 'remote_indicator', 'remote_region', 'availability', 'other']);

function exactFields(value, keys) {
  const data = fields(value);
  if (Object.keys(data).length !== keys.length || !keys.every(key => Object.hasOwn(data, key))) {
    throw new ViewerError('invalidData');
  }
  return data;
}

function parseDiagnostics(value) {
  const data = exactFields(value, ['funnel', ...diagnosticGroups]);
  const funnel = exactFields(data.funnel, funnelStages);
  const stages = funnelStages.map(key => ({label: key, count: count(funnel[key])}));
  if (stages.some((stage, i) => i > 0 && stage.count > stages[i - 1].count)) {
    throw new ViewerError('invalidData');
  }
  const groups = diagnosticGroups.map(key => {
    const labels = new Set();
    const entries = rows(data[key], 5, row => {
      exactFields(row, ['label', 'count']);
      const {label} = row;
      if (typeof label !== 'string' || [...label].length > 80 || labels.has(label) ||
          (key === 'top_rejections' ? !rejectionCodes.has(label) :
            label !== label.trim() || !/[\p{L}\p{N}]/u.test(label) || /[^\p{L}\p{N} +#.-]/u.test(label))) {
        throw new ViewerError('invalidData');
      }
      labels.add(label);
      return {label, count: count(row.count)};
    });
    return {key, entries};
  });
  return {stages, groups};
}

function parseSkillList(raw) {
  if (raw === undefined) return [];
  if (!Array.isArray(raw) || raw.length > 10) throw new ViewerError('invalidData');
  const seen = new Set();
  return raw.map(item => {
    const label = text(item, 80);
    if (label !== label.trim() || !/[\p{L}\p{N}]/u.test(label) || /[^\p{L}\p{N} +#.-]/u.test(label)) {
      throw new ViewerError('invalidData');
    }
    const key = label.toLowerCase();
    if (seen.has(key)) throw new ViewerError('invalidData');
    seen.add(key);
    return label;
  });
}

function parseSnapshot(input, kind) {
  const data = fields(input);
  if (data.schema_version !== 1) throw new ViewerError('invalidData');
  const generated = utc(data.generated_at);
  if (kind === 'jobs') {
    const ids = new Set();
    const matches = rows(data.matches, 100, row => {
      const id = text(row.id, 128);
      if (ids.has(id) || typeof row.fit_percent !== 'number' || !Number.isFinite(row.fit_percent) ||
          row.fit_percent < 0 || row.fit_percent > 100) throw new ViewerError('invalidData');
      ids.add(id);
      const company = text(row.company, 512);
      const rawNames = row.connection_names === undefined ? [] : row.connection_names;
      if (!Array.isArray(rawNames) || rawNames.length > 10) throw new ViewerError('invalidData');
      const connectionNames = rawNames.map(name => text(name, 192));
      const connectionCount = row.connection_count === undefined ? 0 : count(row.connection_count);
      if (connectionNames.length > connectionCount) throw new ViewerError('invalidData');
      const matchedSkills = parseSkillList(row.matched_skills);
      const missingSkills = parseSkillList(row.missing_skills);
      return {title: text(row.title, 512), company,
        description_excerpt: row.description_excerpt === undefined ? '' : text(row.description_excerpt, 2000, true),
        matchedSkills, missingSkills,
        location: text(row.location, 512, true),
        source: text(row.source, 512), url: jobURL(row.url), fit: row.fit_percent,
        salary: row.salary_info === null ? null : text(row.salary_info, 400, true), found: utc(row.matched_at),
        glassdoor: glassdoorURL(row.glassdoor_url, company), connectionNames, connectionCount};
    });
    const diagnostics = Object.hasOwn(data, 'diagnostics') ? parseDiagnostics(data.diagnostics) : null;
    return {generated, matches, diagnostics};
  }
  const sources = rows(data.source_health, 100, row => {
    const fetched = count(row.fetched_count);
    const matched = count(row.matched_count);
    if (!['complete', 'partial', 'unavailable'].includes(row.status) ||
        !['description', 'title_location_only'].includes(row.detail_mode) || matched > fetched) {
      throw new ViewerError('invalidData');
    }
    return {source: text(row.source, 512), status: row.status, details: row.detail_mode, fetched, matched};
  });
  const skills = rows(data.skill_candidates, 100, row => ({skill: text(row.skill, 240), title: text(row.title, 512),
    company: text(row.company, 512), url: row.url === undefined ? null : jobURL(row.url)}));
  return {generated, sources, skills};
}

async function jsonBody(response, limit) {
  if (!response.body || Number(response.headers.get('content-length')) > limit) {
    void response.body?.cancel().catch(() => {});
    throw new ViewerError('invalidData');
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder('utf-8', {fatal: true});
  let bytes = 0;
  let contents = '';
  let done = false;
  try {
    for (;;) {
      const result = await reader.read();
      if (result.done) { done = true; break; }
      bytes += result.value.byteLength;
      if (bytes > limit) throw new ViewerError('invalidData');
      contents += decode(result.value, true);
    }
    contents += decode(undefined, false);
    try { return JSON.parse(contents); } catch { throw new ViewerError('invalidData'); }
  } finally {
    if (!done) void reader.cancel().catch(() => {});
    reader.releaseLock();
  }
  function decode(chunk, stream) {
    try { return decoder.decode(chunk, {stream}); } catch { throw new ViewerError('invalidData'); }
  }
}

async function github(repo, token, signal, file = '') {
  const options = {method: 'GET', redirect: 'error', credentials: 'omit', cache: 'no-store', referrerPolicy: 'no-referrer',
    signal, headers: {Accept: file ? 'application/vnd.github.raw+json' : 'application/vnd.github+json', Authorization: `Bearer ${token}`}};
  const response = await fetch(`${API}/repos/${repo}${file}`, options);
  if (!response.ok) {
    void response.body?.cancel().catch(() => {});
    throw new ViewerError(response.status === 404 ? (file ? 'missing' : 'repoMissing') : 'failed');
  }
  return jsonBody(response, file ? 1_048_576 : 65_536);
}

const element = id => document.getElementById(id);
const tabs = ['jobs', 'audit'];
let locale = resolveInitialLocale();
let demoMode = false;
let session = '';
let active = null;
let artifacts = {};
const validToken = value => typeof value === 'string' &&
  value.length >= 1 && value.length <= 512 && !/[^a-z0-9_-]/i.test(value);
// Consume the handoff before parsing. Saved session credentials persist in sessionStorage until cleared or tab close.
let hadHandoff = false;
try {
  const raw = sessionStorage.getItem('ai_job_radar_handoff');
  sessionStorage.removeItem('ai_job_radar_handoff');
  if (raw && raw.length <= 1024) {
    const handoff = JSON.parse(raw);
    if (handoff && Object.hasOwn(handoff, 'repo') && typeof handoff.repo === 'string' &&
        Object.keys(handoff).every(key => key === 'repo' || key === 'token')) {
      element('repo').value = repositoryName(handoff.repo);
      hadHandoff = true;
      if (Object.hasOwn(handoff, 'token') && validToken(handoff.token)) element('token').value = handoff.token;
    }
  }
} catch { /* Storage is optional; the reader still accepts manual input. */ }
if (!hadHandoff && !element('repo').value) {
  const savedRepo = getSessionKey('githubRepo');
  if (savedRepo) {
    try { element('repo').value = repositoryName(savedRepo); } catch { clearSessionKey('githubRepo'); }
  }
}
let lastRepo = element('repo').value;
const t = key => strings[locale][key] ?? (DEMO_COPY[locale] ?? DEMO_COPY['en-US'])[key];

function renderDemoBanner() {
  const banner = element('demo-banner');
  if (!banner) return;
  const dc = DEMO_COPY[locale] ?? DEMO_COPY['en-US'];
  banner.hidden = !demoMode;
  banner.setAttribute('aria-label', dc.regionLabel);
  const textNode = element('demo-banner-text');
  if (textNode) textNode.textContent = dc.banner;
  const exitBtn = element('exit-demo');
  if (exitBtn) exitBtn.textContent = dc.exit;
}

function make(tag, label) {
  const node = document.createElement(tag);
  if (label !== undefined) node.textContent = label;
  return node;
}

function activateTab(kind, focus = false) {
  for (const name of tabs) {
    const selected = name === kind;
    const tab = element(`${name}-tab`);
    tab.setAttribute('aria-selected', String(selected));
    tab.tabIndex = selected ? 0 : -1;
    element(`${name}-panel`).hidden = !selected;
    if (selected && focus) tab.focus();
  }
}

function translate() {
  document.documentElement.lang = locale;
  document.title = t('title');
  element('language').value = locale;
  for (const node of document.querySelectorAll('[data-t]')) node.textContent = t(node.dataset.t);
  for (const node of document.querySelectorAll('[data-label]')) node.setAttribute('aria-label', t(node.dataset.label));
  renderDemoBanner();
  render();
}

function status(id, value, tone = 'info') {
  renderStatusBanner(element(id), value, tone);
}

function artifactTone(error) {
  return error === 'auditMissing' || error === 'matchesMissing' ? 'warning' : error ? 'error' : active ? 'progress' : 'info';
}

function appendLink(container, title, url) {
  if (!url) { container.textContent = title; return; }
  const anchor = make('a', title);
  anchor.href = url;
  anchor.target = '_blank';
  anchor.rel = 'noopener noreferrer';
  anchor.setAttribute('aria-label', `${title} (${t('newTab')})`);
  container.append(anchor);
}

function labeled(parent, key, value) {
  parent.append(make('p', `${t(key)}: ${value}`));
}

function displayDate(ms) {
  return new Intl.DateTimeFormat(locale, {dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC'}).format(ms);
}

function updateOptions(id, key, values) {
  const select = element(id);
  const selected = select.value;
  const sorted = [...new Set(values)].sort(new Intl.Collator(locale).compare);
  const options = sorted.map(value => new Option(value, value));
  select.replaceChildren(new Option(t(key), ''), ...options);
  select.value = sorted.includes(selected) ? selected : '';
}

function extractJobTags(job) {
  const raw = Array.isArray(job.tags)
    ? job.tags
    : typeof job.description_excerpt === 'string' && job.description_excerpt.includes(',')
      ? job.description_excerpt.split(',')
      : [];
  const tags = [];
  const seen = new Set();
  for (const item of raw) {
    if (typeof item !== 'string') continue;
    const clean = item.trim();
    if (!clean || clean.length > 32 || /[!?:;]|\.\s|\.$|^\s*$/u.test(clean) || clean.split(/\s+/u).length > 4) continue;
    const key = clean.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    tags.push(clean);
    if (tags.length >= 6) break;
  }
  return tags;
}

function renderJobs() {
  const snapshot = artifacts.jobs?.data;
  const result = element('job-results');
  const generated = element('jobs-generated');
  result.replaceChildren();
  generated.hidden = !snapshot;
  generated.textContent = snapshot ? `${t('generated')}: ${displayDate(snapshot.generated)}` : '';
  if (!snapshot) {
    const error = artifacts.jobs?.error;
    status('jobs-status', t(error || (active ? 'loading' : 'noSession')), artifactTone(error));
    return;
  }
  const search = element('search').value.trim().toLocaleLowerCase(locale);
  const source = element('source').value;
  const location = element('location').value;
  const age = element('age').value;
  const since = age === 'all' ? -Infinity : Date.now() - Number(age) * DAY;
  const sortByFit = element('sort').value === 'fit';
  const visible = snapshot.matches.filter(job => (!source || job.source === source) && (!location || job.location === location) &&
    job.found >= since && `${job.title} ${job.company}`.toLocaleLowerCase(locale).includes(search));
  visible.sort((a, b) => (sortByFit ? b.fit - a.fit : 0) || b.found - a.found);
  const number = new Intl.NumberFormat(locale);
  const percent = new Intl.NumberFormat(locale, {style: 'percent', maximumFractionDigits: 2});
  status('jobs-status', !snapshot.matches.length ? t('noJobs') : !visible.length ? t('noFilter') :
    t('count').replace('{shown}', number.format(visible.length)).replace('{total}', number.format(snapshot.matches.length)));
  const fragment = document.createDocumentFragment();
  for (const job of visible) {
    const card = make('li');
    card.className = 'job-card';

    const top = make('div');
    top.className = 'job-card-top';
    const disclosure = companyDisclosure(job.company);
    const kicker = make('span', `${job.source} · ${t(disclosure)}`);
    kicker.className = 'job-kicker';
    if (disclosure === 'undisclosed_staffing') kicker.dataset.disclosure = disclosure;
    const score = make('span', `${t('fit')}: ${percent.format(job.fit / 100)}`);
    score.className = 'job-score';
    top.append(kicker, score);

    const heading = make('h2');
    heading.className = 'job-title';
    appendLink(heading, job.title, job.url);

    const meta = make('p');
    meta.className = 'job-meta';
    const companyEl = make('strong', job.company);
    companyEl.className = 'job-company';
    const metaParts = [];
    if (job.location) metaParts.push(job.location);
    metaParts.push(`${t('foundOn')}: ${displayDate(job.found)} UTC`);
    meta.append(companyEl, ` · ${metaParts.join(' · ')}`);

    card.append(top, heading, meta);

    const matchedSkills = Array.isArray(job.matchedSkills) && job.matchedSkills.length
      ? job.matchedSkills
      : extractJobTags(job);
    const missingSkills = Array.isArray(job.missingSkills) ? job.missingSkills : [];
    const hasTags = matchedSkills.length || missingSkills.length || job.salary || job.connectionNames.length;
    if (hasTags) {
      const tags = make('div');
      tags.className = 'job-tags';
      tags.setAttribute('role', 'list');
      for (const label of matchedSkills) {
        const chip = make('span', `✓ ${label}`);
        chip.className = 'job-tag-matched';
        chip.setAttribute('role', 'listitem');
        chip.setAttribute('aria-label', `${t('matchedSkill')}: ${label}`);
        tags.append(chip);
      }
      for (const label of missingSkills) {
        const chip = make('span', `− ${label}`);
        chip.className = 'job-tag-missing';
        chip.setAttribute('role', 'listitem');
        chip.setAttribute('aria-label', `${t('missingSkill')}: ${label}`);
        tags.append(chip);
      }
      if (job.salary) {
        const sal = make('span', `${t('salary')}: ${job.salary}`);
        sal.className = 'job-tag-salary';
        sal.setAttribute('role', 'listitem');
        tags.append(sal);
      }
      if (job.connectionNames.length) {
        const ref = make('span');
        ref.className = 'job-tag-referral';
        ref.setAttribute('role', 'listitem');
        ref.textContent = `${t('connections')} (${number.format(job.connectionCount)}): ${job.connectionNames.join(', ')}`;
        tags.append(ref);
      }
      card.append(tags);
    }

    const meter = document.createElement('progress');
    meter.className = 'job-meter';
    meter.max = 100;
    meter.value = Math.max(0, Math.min(100, Math.round(job.fit)));
    meter.setAttribute('aria-hidden', 'true');
    card.append(meter);

    const atsExcerpt = job.description_excerpt || [...matchedSkills, ...missingSkills].join(', ');
    const actions = make('div');
    actions.className = 'card-actions';
    appendLink(actions, t('apply'), job.url);
    const tailor = make('button', t('tailorAts'));
    tailor.type = 'button';
    tailor.addEventListener('click', () => {
      try {
        const {title, company} = job;
        sessionStorage.setItem('ats-job-context', JSON.stringify({title, company, description_excerpt: atsExcerpt}));
      } catch {
        // The optimizer supports manual entry when storage is unavailable.
      }
      window.location.assign(demoMode ? 'ats-optimizer.html?demo=1' : 'ats-optimizer.html');
    });
    actions.append(tailor);
    const simulate = make('button', t('simulateInterview'));
    simulate.type = 'button';
    simulate.addEventListener('click', () => {
      try {
        const {title, company} = job;
        sessionStorage.setItem(
          'ats-job-context',
          JSON.stringify({title, company, description_excerpt: atsExcerpt, intent: 'simulate'}),
        );
      } catch {
        // The simulator supports manual entry when storage is unavailable.
      }
      window.location.assign(demoMode ? 'ats-optimizer.html?demo=1#simulator' : 'ats-optimizer.html#simulator');
    });
    actions.append(simulate);
    if (job.glassdoor) {
      appendLink(actions, t('glassdoor'), job.glassdoor);
    } else {
      const searchUrl = companySearchURL(job.company);
      if (searchUrl) appendLink(actions, t('companySearch'), searchUrl);
    }
    card.append(actions);
    fragment.append(card);
  }
  result.append(fragment);
}

function renderDiagnostics() {
  const snapshot = artifacts.jobs?.data;
  const previous = element('scan-diagnostics');
  if (!snapshot?.diagnostics) {
    previous?.remove();
    return;
  }
  const card = previous || make('details');
  card.id = 'scan-diagnostics';
  if (!previous) card.open = snapshot.matches.length === 0;
  card.replaceChildren(make('summary', t('diagnostics')));
  const number = new Intl.NumberFormat(locale);
  const diagnosticList = (entries, translateLabel) => {
    const list = make('ul');
    for (const {label, count} of entries) {
      list.append(make('li', `${translateLabel ? t(label) : label}: ${number.format(count)}`));
    }
    return list;
  };
  card.append(diagnosticList(snapshot.diagnostics.stages, true));
  for (const {key, entries} of snapshot.diagnostics.groups) {
    card.append(make('h2', t(key)),
      entries.length ? diagnosticList(entries, key === 'top_rejections') : make('p', t('none')));
  }
  if (!previous) element('job-results').before(card);
}

function auditSection(key, items, renderItem) {
  const section = make('section');
  section.append(make('h2', t(key)));
  if (!items.length) { section.append(make('p', t('none'))); return section; }
  const list = make('ul');
  list.className = 'results';
  list.setAttribute('role', 'list');
  for (const item of items) {
    const row = make('li');
    renderItem(row, item);
    list.append(row);
  }
  section.append(list);
  return section;
}

function renderAudit() {
  const result = element('audit-results');
  const generated = element('audit-generated');
  const snapshot = artifacts.audit?.data;
  result.replaceChildren();
  generated.hidden = !snapshot;
  generated.textContent = snapshot ? `${t('generated')}: ${displayDate(snapshot.generated)}` : '';
  const error = artifacts.audit?.error;
  const partial = snapshot?.sources.some(source => source.status !== 'complete');
  status('audit-status', t(snapshot ? partial ? 'partialSources' : 'auditReady' : error || (active ? 'loading' : 'noSession')),
    snapshot ? partial ? 'warning' : 'success' : artifactTone(error));
  if (!snapshot) return;
  const number = new Intl.NumberFormat(locale);
  result.append(auditSection('sources', snapshot.sources, (item, source) => {
    item.append(make('h3', source.source));
    labeled(item, 'status', healthLabels[locale][source.status]);
    labeled(item, 'details', healthLabels[locale][source.details]);
    labeled(item, 'fetched', number.format(source.fetched));
    labeled(item, 'matched', number.format(source.matched));
  }), auditSection('skills', snapshot.skills, (item, skill) => {
    const heading = make('h3');
    appendLink(heading, skill.title, skill.url);
    item.append(heading, make('p', skill.company));
    labeled(item, 'skill', skill.skill);
  }));
}

function renderTokenSession() {
  const bar = element('token-session');
  if (!bar) return;
  const activeToken = Boolean(getSessionKey('github'));
  bar.hidden = !activeToken;
  status('token-session-status', activeToken ? t('tokenSessionActive') : '', 'info');
}

function render() {
  const tone = {loading: 'progress', partialResults: 'warning', complete: 'success', cleared: 'info', tokenCleared: 'info'}[session] || 'error';
  status('session-status', session ? t(session) : '', tone);
  renderTokenSession();
  element('load').disabled = !!active;
  for (const name of tabs) element(`${name}-data`).setAttribute('aria-busy', String(!!active));
  const matches = artifacts.jobs?.data?.matches || [];
  element('filters').disabled = !artifacts.jobs?.data;
  updateOptions('source', 'anySource', matches.map(job => job.source));
  updateOptions('location', 'anyLocation', matches.map(job => job.location).filter(Boolean));
  renderJobs();
  renderDiagnostics();
  renderAudit();
}

function clearView(message = '') {
  active?.abort();
  active = null;
  demoMode = false;
  artifacts = {};
  for (const id of ['token', 'search', 'source', 'location']) element(id).value = '';
  element('age').value = 'all';
  element('sort').value = 'date';
  session = message;
  renderDemoBanner();
  render();
}

function clear(message = '') {
  clearAllSessionKeys();
  clearDemoQueryParam();
  clearView(message);
}

function enterDemoMode() {
  active?.abort();
  active = null;
  demoMode = true;
  const nowMs = Date.now();
  artifacts = {
    jobs: {data: buildDemoJobsSnapshot(nowMs)},
    audit: {data: buildDemoAuditSnapshot(nowMs)},
  };
  for (const id of ['search', 'source', 'location']) element(id).value = '';
  element('age').value = 'all';
  element('sort').value = 'fit';
  session = '';
  renderDemoBanner();
  render();
}

function exitDemoMode() {
  clearDemoQueryParam();
  clearView();
}

async function getArtifact(repo, token, signal, kind, file) {
  try { return {data: parseSnapshot(await github(repo, token, signal, file), kind)}; }
  catch (error) {
    const code = error instanceof ViewerError ? error.message : 'failed';
    return {error: code === 'missing' ? kind === 'jobs' ? 'matchesMissing' : 'auditMissing' : code};
  }
}

async function load(event) {
  event.preventDefault();
  if (active) return;
  const tokenInput = element('token');
  let token = tokenInput.value.trim() || getSessionKey('github');
  clearDemoQueryParam();
  clearView();
  let controller;
  let timer;
  try {
    const repo = repositoryName(element('repo').value);
    if (!validToken(token)) throw new ViewerError('invalidToken');
    setSessionKey('github', token);
    setSessionKey('githubRepo', repo);
    controller = new AbortController();
    active = controller;
    const signal = controller.signal;
    timer = setTimeout(() => controller.abort(), 12_000);
    session = 'loading';
    render();
    const meta = fields(await github(repo, token, signal));
    if (active !== controller) return;
    signal.throwIfAborted();
    if (meta.private !== true || (meta.visibility !== undefined && meta.visibility !== 'private') ||
        typeof meta.full_name !== 'string' || meta.full_name.toLowerCase() !== repo.toLowerCase()) {
      throw new ViewerError('privateRequired');
    }
    const jobsRequest = getArtifact(repo, token, signal, 'jobs', '/contents/data/latest_matches.json');
    const auditRequest = getArtifact(repo, token, signal, 'audit', '/contents/data/latest_audit.json');
    token = '';
    const [jobs, audit] = await Promise.all([jobsRequest, auditRequest]);
    if (active !== controller) return;
    artifacts = {jobs, audit};
    session = jobs.data && audit.data ? 'complete' : jobs.data || audit.data ? 'partialResults' : 'failed';
  } catch (error) {
    if (!controller || active === controller) session = error instanceof ViewerError ? error.message : 'failed';
  } finally {
    token = '';
    clearTimeout(timer);
    if (!controller || active === controller) {
      active = null;
      render();
    }
  }
}

for (const kind of tabs) element(`${kind}-tab`).addEventListener('click', () => activateTab(kind));
element('tabs').addEventListener('keydown', event => {
  if (event.key === 'Home' || event.key === 'End' || event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
    const selected = tabs.findIndex(kind => element(`${kind}-tab`).getAttribute('aria-selected') === 'true');
    event.preventDefault();
    activateTab(event.key === 'Home' ? 'jobs' : event.key === 'End' ? 'audit' : tabs[1 - selected], true);
  }
});
element('language').addEventListener('change', event => {
  const value = event.currentTarget.value;
  if (Object.hasOwn(strings, value)) {
    locale = value;
    saveLocalePreference(value);
    translate();
  }
});
for (const event of ['input', 'change']) element('repo').addEventListener(event, () => {
  const value = element('repo').value;
  if (value !== lastRepo) {
    lastRepo = value;
    clearSessionKey('github');
    clearSessionKey('githubRepo');
    clearView();
  }
});
element('token').addEventListener('input', () => {
  const value = element('token').value.trim();
  if (validToken(value)) setSessionKey('github', value);
  renderTokenSession();
});
element('clear-token')?.addEventListener('click', () => {
  clearSessionKey('github');
  clearSessionKey('githubRepo');
  element('token').value = '';
  session = 'tokenCleared';
  render();
  element('token').focus();
});
element('search').addEventListener('input', renderJobs);
for (const id of ['source', 'location', 'age', 'sort']) element(id).addEventListener('change', renderJobs);
element('access-form').addEventListener('submit', load);
element('clear').addEventListener('click', () => clear('cleared'));
element('start-demo')?.addEventListener('click', enterDemoMode);
element('exit-demo')?.addEventListener('click', exitDemoMode);
window.addEventListener('pagehide', () => clearView());
window.addEventListener('beforeunload', () => clearView());
translate();
if (isDemoRequested()) enterDemoMode();
