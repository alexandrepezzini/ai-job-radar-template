// Static browser vocabulary generated from config.SKILL_WEIGHTS keys and config.skill_alias_index().
// The offline parity test checks both the vocabulary and the resulting matches.
export const SKILL_VOCABULARY = Object.freeze({
  "amazon web services": "aws",
  "api": "api",
  "apis": "api",
  "application programming interface": "api",
  "application programming interfaces": "api",
  "atlassian": "atlassian",
  "aws": "aws",
  "ci/cd": "ci/cd",
  "cloud": "cloud",
  "cyber security": "security",
  "cybersecurity": "security",
  "dns": "dns",
  "docker": "docker",
  "escalation": "escalation",
  "forensics": "forensics",
  "incident response": "incident response",
  "java": "java",
  "jira": "jira",
  "k8s": "kubernetes",
  "kubernetes": "kubernetes",
  "linux": "linux",
  "logs": "logs",
  "networking": "networking",
  "node": "node",
  "node.js": "node",
  "nodejs": "node",
  "observability": "observability",
  "oracle": "oracle",
  "python": "python",
  "rca": "rca",
  "react": "react",
  "react.js": "react",
  "reactjs": "react",
  "rest api": "rest api",
  "rest apis": "rest api",
  "restful": "rest api",
  "restful api": "rest api",
  "restful apis": "rest api",
  "root cause": "rca",
  "root cause analysis": "rca",
  "security": "security",
  "siem": "siem",
  "splunk": "splunk",
  "sql": "sql",
  "sql server": "sql server",
  "ssl": "ssl",
  "support": "support",
  "terraform": "terraform",
  "troubleshooting": "troubleshooting",
  "typescript": "typescript",
  "webhook": "webhook",
  "webhooks": "webhook",
});

const compact = value => value.normalize("NFC").trim().replace(/\s+/gu, " ");
const key = value => compact(value).toLowerCase();
const folded = value => key(value).normalize("NFD").replace(/\p{M}/gu, "");
const escapeRegex = value => value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const alternatives = Object.keys(SKILL_VOCABULARY).sort((a, b) => b.length - a.length).map(escapeRegex).join("|");
const skillPattern = new RegExp(`(?<![\\p{L}\\p{M}\\p{N}_+#])(?:${alternatives})(?![\\p{L}\\p{M}\\p{N}_+#])`, "gu");
const skill = `(?<skill>${alternatives})`;
const years = "(?<years>0|[1-9]\\d?)";
const unit = "(?:years?|yrs?|anos?|años?)";
const durationClaim = `${years}(?<plus>\\+)? ${unit}`;
const explicitDurations = [
  new RegExp(`^${skill}\\s*=\\s*${years}(?:(?<plus>\\+) ${unit}|(?: ${unit})?)$`, "u"),
  new RegExp(`^${skill}:? ${durationClaim}$`, "u"),
  new RegExp(`^${skill} \\(${durationClaim}\\)$`, "u"),
  new RegExp(`^${durationClaim} (?:of |in |de |em |en )${skill}$`, "u"),
];

const workHeading = /^(?:(?:work |professional )?experience|employment(?: history)?|career history|experiencia(?: profissional| laboral| profesional)?|historico profissional|historial laboral)$/u;
const otherHeading = /^(?:(?:education|educacao|educacion)(?: (?:&|and|e|y) (?:certifications|certificacoes|certificaciones))?|formacao(?: academica)?|formacion(?: academica)?|(?:technical |core |top )?skills|(?:habilidades|competencias|principais competencias|aptitudes principales)(?: tecnicas)?|certifications|certificacoes|certificaciones|(?:personal |academic |selected |side )?projects|projetos(?: pessoais| academicos)?|proyectos(?: personales| academicos)?|growth(?: & achievements)?|(?:professional |career )?summary|(?:professional )?(?:development|training)|desenvolvimento profissional|desarrollo profesional|resumo|resumen|languages|idiomas|interests|achievements|references|awards|volunteering|contact|contato|contacto)$/u;
const titleLabel = /^(?:job title|position|role|title|cargo|puesto|funci[oó]n|funç[aã]o)\s*:\s*/iu;
const bullet = /^(?:[-*•●▪◦·]\s+|\d+[.)]\s+)/u;
const englishRole = /^(?:(?:senior|staff|principal|lead|junior|mid|associate|enterprise|technical|application|product|security|software|backend|frontend|full[- ]stack|devops|sre|data|qa|solutions?|customer|incident|site|systems?|network|it|support|cloud|platform|escalation|reliability|test|integration|implementation|service|success|program|project|business|quality|assurance|database|research|design|operations) ){1,5}(?:engineer|developer|analyst|architect|specialist|manager|administrator|consultant|lead|technician|designer|scientist)$/u;
const romanceRole = /^(?:engenheir[oa]|ingenier[oa]|analista|desenvolvedor[a]?|desarrollador[a]?|especialista|consultor[a]?|tecnic[oa]|gerente)(?: (?:de|em|en|del))? (?:(?:suporte|soporte|tecnic[oa]|software|dados|datos|sistemas|redes|seguranca|seguridad|nuvem|nube|qualidade|calidad|projetos|proyectos|aplicacoes|aplicaciones|senior|junior|pleno)(?: |$)){1,4}$/u;
const months = [
  "jan january janeiro ene enero", "feb february fev fevereiro febrero", "mar march marco marzo",
  "apr april abr abril", "may mai maio mayo", "jun june junho junio", "jul july julho julio",
  "aug august ago agosto", "sep sept september set setembro septiembre setiembre",
  "oct october out outubro octubre", "nov november novembro noviembre", "dec december dez dezembro dic diciembre",
];
const monthNumbers = new Map(months.flatMap((names, index) => names.split(" ").map(name => [name, index])));
const month = `(?:${[...monthNumbers.keys()].join("|")})`;
const numericMonth = "0?[1-9]|1[0-2]";
const year = "(?:19|20)\\d{2}";
const date = `(?:(?:${month}\\.? (?:de )?|(?:${numericMonth})[/.-])?${year}|${year}[-/](?:${numericMonth}))`;
const ongoing = "present|current|now|atual|presente|hoje|o presente|o momento|hoy|actualidad|la actualidad";
const monthUnits = "(?:months?|mos?|mes(?:es)?)";
const duration = `(?:[0-9]{1,2} ${unit}(?:(?: (?:and|e|y))? [0-9]{1,2} ${monthUnits})?|[0-9]{1,2} ${monthUnits})`;
const period = new RegExp(`(?:^|[ |,(])(${date})(?: *[-–—] *| (?:to|a|ate|hasta) )(${date}|${ongoing})\\)?(?: *\\(${duration}\\)| *[·•] *${duration})?$`, "u");
const endpoint = new RegExp(`^(?:(?:(${month})\\.? (?:de )?|(${numericMonth})[/.-]))?(${year})(?:[-/](${numericMonth}))?$`, "u");
const tools = "tools|technologies|tech stack|ferramentas|tecnologias|herramientas";
const directAction = "used|using|work(?:ed|ing) with|built [\\p{L} ]{1,40} with|usou|usei|utilizou|utilizei|uso|use|utilizo|utilice|trabalh(?:ou|ei) com|trabaj[eo] con";
const exactUsage = new RegExp(
  `^(?:(?:${tools}): ?|(?:${directAction}) )`
  + `((?:${alternatives})(?:(?:[,;/] *(?:(?:and|e|y) )?| (?:and|e|y) )(?:${alternatives}))*)[.!;]?$`, "u",
);
const directProse = new RegExp(`^(?:${directAction}) (?:${alternatives})(?![\\p{L}\\p{N}_+#])`, "u");
const workAction = /^(?:developed|implemented|maintained|automated|managed|supported|deployed|integrated|administered|analysed|analyzed|built|configured|designed|diagnosed|engineered|investigated|monitored|operated|optimized|resolved|tested|troubleshot|provisioned|provided (?:technical )?support|responsible for|hands-on (?:work|experience) with|desenvolveu|desenvolvi|implementou|implementei|manteve|mantive|automatizou|automatizei|administrei|analisei|configurei|investiguei|monitorei|resolvi|responsavel por|desarrollo|desarrolle|implemento|implemente|mantuvo|mantuve|automatizo|automatice|administro|administre|analizo|analice|configuro|configure|investigo|monitoreo|resolvio|responsable de|diagnostico de)\b/u;
const limitedUsage = /\b(?:not|never|briefly|without|training|courses?|rarely|occasionally|only|no|apenas|somente|sem|nao|nunca|curso|sin|brevemente|raramente|ocasionalmente|solo|treinamento|capacitacion|learning|exposure|familiar(?:ity)? with|proof of concept|short[- ]term|(?:a )?(?:short|brief|limited) (?:pilot|project|assignment|rotation))\b|n['’]t\b/u;
const skillDuration = /\b(?:\d+(?:[.,]\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|several|few|um|uma|un|una|dois|duas|dos|tres|quatro|cuatro|cinco|seis|sete|siete|oito|ocho|nove|nueve|dez|diez) (?:years?|yrs?|months?|mos?|weeks?|days?|anos?|mes(?:es)?|semanas?|dias?)\b/u;
const externalContext = / (?:for|at|with) (?:an? |the )?(?:company|client|customer|vendor|partner|team) (?:with|using|that (?:uses|used))\b/u;
const indirectAction = /\b(?:partnered|collaborated|worked alongside|paired|coordinated|liaised|colaborou|colaborei|colaboro|colabore|em parceria)\b/u;
const indirectSkill = /^(?: (?:team|department|vendor|company|channel|course)\b)/u;
const locationLine = /^(?:remote|hybrid|on[- ]?site|remoto|hibrido|presencial|[\p{L}\p{M}][\p{L}\p{M} .'-]{0,48}(?:, [\p{L}\p{M}][\p{L}\p{M} .'-]{0,48}){1,2}(?: (?:\((?:remote|hybrid|on[- ]?site|remoto|hibrido|presencial)\)|area))?)$/u;
const companyLine = /^[^:]{1,120} [·•] (?:full[- ]time|part[- ]time|self[- ]employed|freelance|contract|internship|apprenticeship|temporary|tempo integral|meio periodo|autonomo|estagio|jornada completa|jornada parcial|contrato|practicas)$/u;
const titleChars = /^[\p{L}\p{M}\p{N} .&+'’/#()\p{Pd}]+$/u;
const invalidText = /[\p{Cc}\p{Cf}\p{Cs}]/u;
const linkLike = /^(?:www\.)|[a-z0-9-]+\.[a-z]{2,}\//iu;

/** @param {string} line A single line of reviewed text. */
export function isEmploymentHeading(line) {
  return workHeading.test(folded(line.trim().replace(/^[#* ]+|[* :]+$/gu, '')));
}

/** @param {string} line A single line of reviewed text. */
export function reviewHeading(line) {
  const trimmed = line.trim();
  const markdown = /^#{1,6}[ \t]+(.+)$/u.exec(trimmed);
  if (markdown) return markdown[1];
  const heading = folded(trimmed.replace(/^[* ]+|[* :]+$/gu, ""));
  return workHeading.test(heading) || otherHeading.test(heading) ? trimmed : null;
}

/** @typedef {[number, number]} MonthInterval */

/** @param {string} value @returns {number|null} */
function monthIndex(value) {
  const match = endpoint.exec(value);
  if (!match) return null;
  const [, named, numeric, year, isoMonth] = match;
  const month = numeric ?? isoMonth;
  const offset = (named ? monthNumbers.get(named) : month ? Number(month) - 1 : 0) ?? 0;
  return Number(year) * 12 + offset;
}

/** @param {RegExpExecArray} match @param {number} currentMonth @returns {MonthInterval|null} */
function roleInterval(match, currentMonth) {
  const start = monthIndex(match[1]);
  const end = monthIndex(match[2]) ?? currentMonth;
  return start !== null && start < end && end <= currentMonth ? [start, end] : null;
}

/** @param {string} line @returns {RegExpExecArray|null} */
function standalonePeriod(line) {
  const text = folded(line);
  if (text.length > 200) return null;
  const match = period.exec(text);
  return match && (match.index === 0 || (match.index === 1 && text.startsWith("("))) ? match : null;
}

/** @param {string} entry @returns {{text: string, prose: boolean}|null} */
function roleUsage(entry, inDatedBlock = false) {
  if (entry.length > 500) return null;
  const normalized = folded(entry);
  // A hyphenated estimate such as "six-month" is also a shorter duration,
  // not evidence of use throughout the employment interval.
  if (limitedUsage.test(normalized) || skillDuration.test(normalized.replace(/\p{Pd}/gu, ' '))) return null;
  const exact = exactUsage.exec(normalized);
  if (exact) return {text: exact[1], prose: false};
  // Only the affirmative duty counts, not a trailing clause about someone else.
  const clause = normalized.split(/;|,? (?:but|however|mas|porem|pero|aunque) |(?:,? (?:and|e|y) )(?=(?:partnered|collaborated|worked alongside|paired|coordinated|liaised|colabor\w+|em parceria)\b)/u, 1)[0].split(externalContext, 1)[0];
  if (indirectAction.test(clause) || /^(?:migrat\w*|transition\w*) (?:from|de)\b/u.test(clause) ||
      /(?:[=:] *\d|\( *\d|\b\d+\s*[–-]\s*\d+)/u.test(clause)) return null;
  return clause && (inDatedBlock || workAction.test(clause) || directProse.test(clause)) ? {text: clause, prose: true} : null;
}

/** @param {string[]} lines @param {number} currentMonth
 * @returns {{titles: string[], intervals: Map<string, MonthInterval[]>}}
 */
function roleEvidence(lines, currentMonth) {
  const titles = new Set();
  /** @type {Map<string, MonthInterval[]>} */
  const intervals = new Map();
  /** @type {MonthInterval|null} */
  let active = null;
  let section = "unmarked";
  let adjacentDateIndex = -1;
  let afterDate = false;
  const first = lines.findIndex(line => line.trim());
  for (const [index, raw] of lines.entries()) {
    if (index <= adjacentDateIndex) continue;
    const line = compact(raw);
    const heading = folded((reviewHeading(line) ?? line).replace(/^[#* ]+|[* :]+$/gu, ""));
    // Extraction appends the optional Growth document after this heading. Its content
    // is not résumé role evidence, even if it contains another work section.
    if (/^growth(?: & achievements)?$/u.test(heading)) break;
    if (workHeading.test(heading) || otherHeading.test(heading.split(":", 1)[0]) || /^#/u.test(line)) {
      section = workHeading.test(heading) ? "work" : "other";
      active = null;
      continue;
    }
    if (!line || section === "other") continue;
    const bulleted = bullet.test(line);
    const entry = line.replace(bullet, "");
    let candidate = entry.replace(titleLabel, "");
    const dated = candidate.length <= 200 ? period.exec(folded(candidate)) : null;
    if (dated) candidate = candidate.slice(0, dated.index).replace(/[\s,|:–—(-]+$/u, "");
    const title = key(candidate.split(/\s+(?:at|na|no)\s+|\s*\|\s*|\s+[-–—]\s+/iu, 1)[0]);
    const recognizedTitle = englishRole.test(folded(title)) || romanceRole.test(folded(title));
    // Employment attribution does not require the header to match the job-title
    // vocabulary. Inside a work section, allow a name-like header followed by
    // one export employer line and a standalone period; do not infer a title.
    const employer = dated ? candidate : entry;
    const employerKey = folded(employer);
    const headerLike = employer.length <= 140 && !invalidText.test(raw.trim()) && !linkLike.test(employer) &&
      titleChars.test(employer) && !workAction.test(employerKey) && !roleUsage(employer) &&
      !limitedUsage.test(employerKey) && !indirectAction.test(employerKey);
    let nearbyDateIndex = lines[index + 1]?.trim() ? index + 1 : index + 2;
    if ((recognizedTitle || headerLike) && companyLine.test(folded(lines[nearbyDateIndex] ?? ""))) nearbyDateIndex++;
    const adjacent = section === "work" && !dated ? standalonePeriod(lines[nearbyDateIndex] ?? "") : null;
    if (recognizedTitle) {
      active = null;
      const labeled = titleLabel.test(entry);
      const contactHeader = index === first && /^[^|]+\|\s*\[(?:EMAIL|PHONE|URL)_REMOVED\]$/u.test(entry);
      if ((section === "work" || (!bulleted && (labeled || dated || contactHeader))) &&
          (!bulleted || labeled || dated || adjacent || /\|\s*\S/u.test(candidate))) {
        if (titles.size < 3) titles.add(title);
        const dates = dated ?? adjacent;
        if (adjacent) adjacentDateIndex = nearbyDateIndex;
        active = dates ? roleInterval(dates, currentMonth) : null;
        afterDate = active !== null;
      }
      continue;
    }
    // Employer-only headers are evidence only inside a recognized employment section.
    const dates = dated ?? adjacent;
    if (section === "work" && !bulleted && headerLike && dates) {
      active = roleInterval(dates, currentMonth);
      afterDate = active !== null;
      if (adjacent) adjacentDateIndex = nearbyDateIndex;
      continue;
    }
    const usage = dated ? null : roleUsage(entry, active !== null && !locationLine.test(folded(entry)));
    const location = afterDate && !bulleted && !usage && locationLine.test(folded(entry));
    afterDate = false;
    if (!active || !usage) {
      if ((!bulleted && !location && !usage) || dated) active = null;
      continue;
    }
    for (const match of usage.text.matchAll(skillPattern)) {
      if (usage.prose && indirectSkill.test(usage.text.slice(match.index + match[0].length))) continue;
      const canonical = SKILL_VOCABULARY[match[0]];
      if (!intervals.has(canonical)) intervals.set(canonical, []);
      intervals.get(canonical).push(active);
    }
  }
  return { titles: [...titles], intervals };
}

/** @param {MonthInterval[]} intervals @returns {number} */
function unionYears(intervals) {
  let total = 0;
  let end = 0;
  for (const [start, stop] of intervals.toSorted(([a], [b]) => a - b)) {
    total += Math.max(0, stop - Math.max(start, end));
    end = Math.max(end, stop);
  }
  const years = Math.floor(total / 12);
  return total ? Math.min(35, Math.max(1, years)) : 0;
}

/** @param {string[]} lines @param {Map<string, MonthInterval[]>} intervals
 * @returns {Record<string, number>}
 */
function skillYears(lines, intervals) {
  const matches = new Map();
  for (const line of lines) {
    // A duration applies only to a whole skill-duration clause, never to surrounding prose or another skill.
    for (const raw of line.split(/;|(?<!\d),|,(?!\d)/u)) {
      const clause = key(raw.trim().replace(bullet, "").replace(/^(?:skills|habilidades|competências|competencias)\s*:\s*/iu, ""));
      for (const match of clause.matchAll(skillPattern)) {
        const canonical = SKILL_VOCABULARY[match[0]];
        if (!matches.has(canonical)) matches.set(canonical, new Set());
      }
      for (const pattern of explicitDurations) {
        const match = pattern.exec(clause);
        if (!match) continue;
        const count = Number(match.groups.years);
        if (count <= 35 && (count > 0 || !match.groups.plus)) {
          matches.get(SKILL_VOCABULARY[match.groups.skill]).add(count);
        }
        break;
      }
    }
  }
  return Object.fromEntries([...matches].map(([name, counts]) => [name,
    counts.size ? (counts.size === 1 ? [...counts][0] : 0) : unionYears(intervals.get(name) ?? []),
  ]));
}

/**
 * Suggest editable fields from reviewed plain text in memory. Explicit whole-year
 * counts take precedence; conflicting counts stay unknown. Otherwise use the union
 * of dated résumé roles with direct skill evidence. Dates are half-open month ranges,
 * bare years use January, and partial years round down. Zero means unknown.
 * @param {string} text Reviewed résumé text, not a file or URL.
 * @param {Date} [now] UTC date for ongoing roles.
 * @returns {{titles: string[], experienceYears: Record<string, number>}}
 */
export function suggestProfile(text, now = new Date()) {
  if (typeof text !== "string") throw new TypeError("Expected profile text");
  const lines = text.split(/\r\n?|\n/u);
  const {titles, intervals} = roleEvidence(lines, now.getUTCFullYear() * 12 + now.getUTCMonth());
  return {titles, experienceYears: skillYears(lines, intervals)};
}

// Keep in sync with core_setup.suggest_adjacent_titles.
const roleTaxonomy = [
  ['aws|cloud|docker|kubernetes|ci/cd|observability', /devops|platform engineer|site reliability|cloud engineer/iu,
    ['DevOps Engineer', 'Site Reliability Engineer', 'Platform Engineer']],
  ['support|jira|escalation|atlassian|ticketing', /support|service desk|suporte|soporte/iu,
    ['Technical Support Engineer', 'IT Support Specialist', 'Application Support Analyst']],
  ['security|siem|forensics|incident response', /security|segurança|seguridad|\bsoc\b/iu,
    ['Security Analyst', 'SOC Analyst', 'Incident Response Analyst']],
  ['api|rest api|java|node|python|react', /developer|software|desenvolvedor|desarrollador/iu,
    ['Software Engineer', 'Backend Developer', 'Full Stack Developer']],
  ['sql|oracle|analytics', /data analyst|business intelligence|analista de dados|analista de datos/iu,
    ['Data Analyst', 'Business Intelligence Analyst', 'Reporting Analyst']],
];

export function newRoleTitles(candidates, current) {
  const seen = new Set(current.split(',').map(title => title.trim().replace(/\s+/gu, ' ').toLowerCase()));
  const titles = [];
  for (const value of candidates) {
    if (typeof value !== 'string' || value.length > 80 ||
        !/^\p{L}[\p{L}\p{M}\p{N} .+#&()/-]*$/u.test(value) || /[\r\n]/u.test(value)) continue;
    const title = value.trim().replace(/ +/gu, ' ');
    const key = title.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    titles.push(title);
    if (titles.length === 6) break;
  }
  return titles;
}

export function suggestAdjacentTitles(skills, current) {
  const known = new Set([...skills].map(skill => SKILL_VOCABULARY[skill.toLowerCase()] ?? skill.toLowerCase()));
  const candidates = roleTaxonomy.flatMap(([keys, titlePattern, titles]) =>
    keys.split('|').some(key => known.has(key)) || titlePattern.test(current.replace(/\s+/gu, ' ')) ? titles : []);
  return newRoleTitles(candidates, current);
}

/**
 * Build a remote LinkedIn jobs-search link solely from user-selected titles and region.
 * The first five distinct valid titles retain their display case; quotes are removed
 * before wrapping each phrase. A nonblank region, including Worldwide, is passed as
 * location like in the local wizard. This does not open or fetch the link.
 * @param {string|string[]} input Comma-separated field or individual title strings.
 * @param {string} [region] Optional location field.
 * @returns {{titles: string[], url: string|null}} Null URL when no valid titles remain.
 */
export function buildLinkedInSearch(input, region = "") {
  const entries = typeof input === "string" ? input.split(",") : Array.isArray(input) ? input : [];
  const titles = new Map();
  for (const entry of entries) {
    if (typeof entry !== "string" || invalidText.test(entry)) continue;
    const title = compact(entry.replace(/["“”„‟]/gu, " "));
    if (title.length > 80 || !/\p{L}/u.test(title) || !titleChars.test(title) || linkLike.test(title)) continue;
    const identity = key(title);
    if (!titles.has(identity)) titles.set(identity, title);
    if (titles.size === 5) break;
  }
  const selected = [...titles.values()];
  if (!selected.length) return { titles: selected, url: null };
  const url = new URL("https://www.linkedin.com/jobs/search/");
  url.searchParams.set("keywords", selected.map(title => `"${title}"`).join(" OR "));
  if (typeof region === "string" && !invalidText.test(region)) {
    const location = compact(region);
    if (location.length <= 120 && /^[\p{L}\p{M}\p{N} .,'’&()\p{Pd}]+$/u.test(location) && /\p{L}/u.test(location)) {
      url.searchParams.set("location", location);
    }
  }
  url.searchParams.set("f_WT", "2");
  return { titles: selected, url: url.href };
}
