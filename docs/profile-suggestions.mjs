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
const years = "(?<years>[1-9]\\d?)";
const unit = "(?:years?|yrs?|anos?|años?)";
const explicitDurations = [
  new RegExp(`^${skill}\\s*=\\s*${years}(?: ${unit})?$`, "u"),
  new RegExp(`^${skill}:? ${years} ${unit}$`, "u"),
  new RegExp(`^${skill} \\(${years} ${unit}\\)$`, "u"),
  new RegExp(`^${years} ${unit} (?:of |in |de |em |en )${skill}$`, "u"),
];

const workHeading = /^(?:(?:work |professional )?experience|employment(?: history)?|career history|experiencia(?: profissional| laboral| profesional)?|historico profissional|historial laboral)$/u;
const otherHeading = /^(?:education|educacao|educacion|formacao(?: academica)?|formacion(?: academica)?|(?:technical |core |top )?skills|(?:habilidades|competencias|principais competencias|aptitudes principales)(?: tecnicas)?|certifications|certificacoes|certificaciones|projects|projetos|proyectos|growth(?: & achievements)?|summary|resumo|resumen|languages|idiomas|interests|achievements|references|awards|volunteering|contact|contato|contacto)$/u;
const titleLabel = /^(?:job title|position|role|title|cargo|puesto|funci[oó]n|funç[aã]o)\s*:\s*/iu;
const bullet = /^(?:[-*•●▪◦·]\s+|\d+[.)]\s+)/u;
const englishRole = /^(?:(?:senior|staff|principal|lead|junior|mid|associate|enterprise|technical|application|product|security|software|backend|frontend|full[- ]stack|devops|sre|data|qa|solutions?|customer|incident|site|systems?|network|it|support|cloud|platform|escalation|reliability|test|integration|implementation|service|success|program|project|business|quality|assurance|database|research|design|operations) ){1,5}(?:engineer|developer|analyst|architect|specialist|manager|administrator|consultant|lead|technician|designer|scientist)$/u;
const romanceRole = /^(?:engenheir[oa]|ingenier[oa]|analista|desenvolvedor[a]?|desarrollador[a]?|especialista|consultor[a]?|tecnic[oa]|gerente)(?: (?:de|em|en|del))? (?:(?:suporte|soporte|tecnic[oa]|software|dados|datos|sistemas|redes|seguranca|seguridad|nuvem|nube|qualidade|calidad|projetos|proyectos|aplicacoes|aplicaciones|senior|junior|pleno)(?: |$)){1,4}$/u;
const month = "(?:jan|january|janeiro|ene|enero|feb|february|fev|fevereiro|febrero|mar|march|março|marco|marzo|"
  + "apr|april|abr|abril|may|mai|maio|mayo|jun|june|junho|junio|jul|july|julho|julio|aug|august|ago|agosto|"
  + "sep|sept|september|set|setembro|septiembre|setiembre|oct|october|out|outubro|octubre|"
  + "nov|november|novembro|noviembre|dec|december|dez|dezembro|dic|diciembre)";
const date = `(?:(?:${month}\\.? (?:de )?|(?:0?[1-9]|1[0-2])\\/)?(?:19|20)\\d{2})`;
const period = new RegExp(`(?:^|[ |,(])${date}(?: *[-–—] *| (?:to|a|at[eé]|hasta) )(?:${date}|present|current|atual|presente|actualidad)\\)?$`, "iu");
const titleChars = /^[\p{L}\p{M}\p{N} .&+'’/#()\p{Pd}]+$/u;
const invalidText = /[\p{Cc}\p{Cf}\p{Cs}]/u;
const linkLike = /^(?:www\.)|[a-z0-9-]+\.[a-z]{2,}\//iu;

/** @param {string} line A single line of reviewed text. */
export function reviewHeading(line) {
  const trimmed = line.trim();
  const markdown = /^#{1,6}[ \t]+(.+)$/u.exec(trimmed);
  if (markdown) return markdown[1];
  const heading = folded(trimmed.replace(/^[* ]+|[* :]+$/gu, ""));
  return workHeading.test(heading) || otherHeading.test(heading) ? trimmed : null;
}

/** @param {string[]} lines */
function recognizedRoles(lines) {
  const titles = new Set();
  let section = "unmarked";
  const first = lines.findIndex(line => line.trim());
  for (const [index, raw] of lines.entries()) {
    const line = compact(raw);
    const heading = folded((reviewHeading(line) ?? line).replace(/^[#* ]+|[* :]+$/gu, ""));
    if (workHeading.test(heading)) {
      section = "work";
      continue;
    }
    if (otherHeading.test(heading.split(":", 1)[0]) || /^#/u.test(line)) {
      section = "other";
      continue;
    }
    if (!line || section === "other" || line.length > 200) continue;
    const bulleted = bullet.test(line);
    if (bulleted && section !== "work") continue;
    const entry = line.replace(bullet, "");
    const labeled = titleLabel.test(entry);
    const contactHeader = index === first && /^[^|]+\|\s*\[(?:EMAIL|PHONE|URL)_REMOVED\]$/u.test(entry);
    let candidate = entry.replace(titleLabel, "");
    const dated = period.exec(candidate);
    if (dated) candidate = candidate.slice(0, dated.index).replace(/[\s,|:–—(-]+$/u, "");
    if (bulleted && !labeled && !dated && !/\|\s*\S/u.test(candidate)) continue;
    if (!labeled && !dated && !contactHeader && section !== "work") continue;
    // Extract the complete first field, never an internal job phrase from prose.
    candidate = key(candidate.split(/\s+(?:at|na|no)\s+|\s*\|\s*|\s+[-–—]\s+/iu, 1)[0]);
    if (englishRole.test(folded(candidate)) || romanceRole.test(folded(candidate))) titles.add(candidate);
    if (titles.size === 3) break;
  }
  return [...titles];
}

function skillYears(lines) {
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
        if (count <= 35) matches.get(SKILL_VOCABULARY[match.groups.skill]).add(count);
        break;
      }
    }
  }
  return Object.fromEntries([...matches].map(([name, counts]) => [name, counts.size === 1 ? [...counts][0] : 0]));
}

/**
 * Suggest editable fields from reviewed plain text in memory. Role lines require a
 * recognizable title and structural evidence from a work section, title field,
 * dates, or a document header paired with a redacted contact marker.
 * Skills use the config taxonomy, preferring the longest match. Only a directly
 * stated, unambiguous whole-year count (1–35) is suggested; 0 means unknown.
 * No tenure is calculated and this intentionally does not replicate Python inference.
 * @param {string} text Reviewed résumé text, not a file or URL.
 * @returns {{titles: string[], experienceYears: Record<string, number>}}
 */
export function suggestProfile(text) {
  if (typeof text !== "string") throw new TypeError("Expected profile text");
  const lines = text.split(/\r\n?|\n/u);
  return { titles: recognizedRoles(lines), experienceYears: skillYears(lines) };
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
