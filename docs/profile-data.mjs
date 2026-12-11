import {isEmploymentHeading} from './profile-suggestions.mjs';

const URL_PATTERN = /(?<![\p{L}\p{M}\p{N}_.@/-])(?:https?:\/\/|(?:mailto|tel):|\/\/|www\.|(?:[\w-]+\.)*(?:linkedin\.com|github\.com|gitlab\.com)\/)[^\s<>\[\]{}"]+/giu;
const EMAIL_PATTERN = /(?<![\p{L}\p{M}\p{N}_.+%'-])[\p{L}\p{M}\p{N}_.+%'-]+@[\p{L}\p{M}\p{N}-]+(?:\.[\p{L}\p{M}\p{N}-]+)+/giu;
const PHONE_PATTERN = /(?<![\p{L}\p{N}_.+])(?:\+?\d{1,3}[ .\u00a0-]?)?(?:\(\d{2,3}\)|\d{2,3})[ .\u00a0-]?\d{3,5}[ .\u00a0-]?\d{4}(?![\p{L}\p{N}_]|[.,]\d)/gu;
const INVISIBLE = /[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\u061c]/gu;
const STREET = /\b(?:Rua|Av\.|Avenida|Travessa|Street|St\.|Ave\.|Road|Rd\.|Blvd\.|Calle|Col\.|Colonia|N[uú]mero|Piso)[ \t]+/giu;
const POSTAL = /\b\d{5}-?\d{3}\b/gu;
const CURRENCY = /(?:[$€£]|\b(?:USD|BRL|MXN|EUR|GBP)\b)[ \t]*$/iu;
const PERSONAL_FIELDS = [
  [/\b(RG\b[ \t]*[.:#°-]?[ \t]*)(?:[a-z]{2}[- ]?)?\d{1,2}\.?\d{3}\.?\d{3}[- ]?[\dx]\b/giu, "$1[ID_REMOVED]"],
  [/\b(C\s*\.\s*P\.[ \t]*[.:#°-]?[ \t]*)\d{5}\b/giu, "$1[ID_REMOVED]"],
  [/^(?<label>[ \t]*(?:full name|name|nome completo|nome|nombre completo|nombre)[ \t]*:[ \t]*)\S[^\r\n]*/gim,
    "$<label>[NAME_REMOVED]"],
  [/^(?<label>[ \t]*(?:address|endere[çc]o|direcci[óo]n)[ \t]*:[ \t]*)\S[^\r\n]*/gim,
    "$<label>[ADDRESS_REMOVED]"],
  [/\b(date of birth|data de nascimento|fecha de nacimiento|nascimento|dob)\b([ \t]*[.:#°-][ \t]*|[ \t]+(?=\d))[^\s;|][^;|\r\n]*/giu,
    "$1$2[DOB_REMOVED]"],
  [/\b(cpf|cnpj|rg|ssn|curp|rfc|cep)\b([ \t]*[:#]?[ \t]*)(?=[\p{L}\d./-]*\d)[\p{L}\d]+(?:[./-][\p{L}\d]+)*(?![\p{L}\d_]|[./-][\p{L}\d])/giu,
    "$1$2[ID_REMOVED]"],
  [/\b(?:\d{3}\.\d{3}\.\d{3}-\d{2}|\d{2}\.\d{3}\.\d{3}\/\d{4}-\d{2}|\d{3}-\d{2}-\d{4})\b/g,
    "[ID_REMOVED]"],
  [/\b(?:[A-Z]{4}\d{6}[HM][A-Z]{5}[A-Z0-9]\d|[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3})\b/gi,
    "[ID_REMOVED]"],
];

// Atlassian PDF footers can wrap at spaces. Match only a complete export record,
// with bounded gaps and account ID, so ordinary prose beginning "Exported from" stays intact.
const EXPORT_FOOTER = /^[ \t]*Exported[ \t\n]{1,64}from[ \t\n]{1,64}[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}[ \t\n]{1,64}by[ \t\n]{1,64}[\w:-]{1,128}[ \t\n]{1,64}on[ \t\n]{1,64}\d{4}-\d{2}-\d{2}[T \t\n]\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:[ \t]?(?:Z|UTC|GMT|[+-]\d{2}:?\d{2}))?[ \t]*(?:\n|$)/gim;
const EXPORT_MARKER = /(?<![\p{L}\p{M}\p{N}_])exported_from_atlassian_cloud(?![\p{L}\p{M}\p{N}_])/giu;
const REDACTION_MARKERS = /\[(?:URL|EMAIL|NAME|CANDIDATE_NAME|ADDRESS|DOB|ID|PHONE)_REMOVED\]/gu;
const CANDIDATE_MARKER = '[CANDIDATE_NAME_REMOVED]';
const NAME_PARTICLES = new Set('da das de del di do dos du la las los van von'.split(' '));
const NON_NAME_WORDS = new Set((
  'contact skills technical support project management data analytics analysis security cloud machine learning engineer ' +
  'engineering developer software administrator analyst consultant specialist manager architect professional experience work ' +
  'senior junior staff principal lead systems solutions scrum agile sql server python java javascript linux ' +
  'kubernetes incident response active directory site reliability service services network product ' +
  'customer success amazon web microsoft azure google platform windows office quality assurance business intelligence ' +
  'english portuguese spanish ingles portugues espanol native fluent proficiency linkedin github gitlab ' +
  'suporte tecnico tecnica engenharia engenheiro engenheira analista sistemas dados seguranca gestao projetos ' +
  'desenvolvedor desenvolvedora soporte ingenieria ingeniero ingeniera desarrollador desarrolladora gestion ' +
  'proyectos especialista consultor consultora gerente servicio servicios top principais competencias aptitudes ' +
  'principales curriculum vitae education formacao academica formacion sanitized profile resume about me sobre mi mim'
).split(' '));

/** @param {string} text @returns {string} */
function redactCandidateName(text) {
  const lines = text.split('\n', 100);
  for (const rawLine of lines) {
    const line = rawLine.trim().replace(/^[#* ]+|[* ]+$/gu, '');
    if (line === CANDIDATE_MARKER || isEmploymentHeading(line)) return text;
    if (line.length > 120) continue;
    const words = line.split(/\s+/u);
    if (words.length < 2 || words.length > 4 ||
      !words.every(word => /^\p{L}+(?:[-'’‐‑–]\p{L}+)*\.?$/u.test(word))) continue;
    const folded = words.map(word => foldName(word).replace(/\.$/u, ''));
    if (folded.some(word => NON_NAME_WORDS.has(word))) continue;
    const proper = (word, index) => NAME_PARTICLES.has(folded[index]) || /^\p{Lu}/u.test(word);
    if (!words.every(proper) || folded.filter(word => !NAME_PARTICLES.has(word)).length < 2) continue;
    const parts = new Set(folded.flatMap(word => [word, ...word.split(/[-']/u)])
      .filter(word => word.length >= 3 && !NAME_PARTICLES.has(word)));
    // Replace the full name line even when individual tokens are short. Preserve other text and known markers.
    return text.split('\n').map(current => current === rawLine ? current.replace(line, CANDIDATE_MARKER) :
      current.replace(/\[[A-Z_]+_REMOVED\]|\p{L}[\p{L}\p{M}]*(?:[-'’‐‑–][\p{L}\p{M}]+)*/gu, word => {
        if (word.startsWith('[')) return word;
        const normalized = foldName(word);
        return parts.has(normalized) || normalized.split(/[-']/u).some(part => parts.has(part)) ? CANDIDATE_MARKER : word;
      })).join('\n');
  }
  return text;
}

/** @param {string} text */
export function redactionMarkers(text) {
  return text.matchAll(REDACTION_MARKERS);
}

/**
 * Prepare bounded text locally. Count only removed metadata matches, never their contents.
 * @param {string} text
 * @param {boolean} isPdf
 * @param {number} maxChars
 * @returns {{text: string, metadataRemoved: number}}
 */
export function prepareReviewText(text, isPdf, maxChars) {
  if (typeof text !== "string") throw new TypeError("Expected text");
  let metadataRemoved = 0;
  const removeMetadata = () => { metadataRemoved++; return ""; };
  const clean = text.normalize('NFKC').replace(INVISIBLE, '').replace(/\r\n?/gu, "\n")
    .replace(/^[ \t]*exported_from_atlassian_cloud[ \t]*(?:\n|$)/gim, removeMetadata)
    .replace(EXPORT_MARKER, removeMetadata)
    .replace(EXPORT_FOOTER, removeMetadata);
  const normalized = isPdf ? clean.replace(/\n(?:[^\S\n]*\n)+/gu, "\n") : clean;
  const bounded = normalized.slice(0, maxChars);
  return { text: redactCandidateName(redactPersonalDetails(bounded)), metadataRemoved };
}

/**
 * Redact common contact details, identifiers and links in plain text, in memory only.
 * Best effort: not anonymization or HTML sanitization. Pattern families align with offline setup,
 * but unusual formats, other names and contextual identifiers may remain. Review before sharing.
 * @param {string} text
 * @returns {string}
 */
export function redactText(text) {
  return prepareReviewText(text, false, Infinity).text;
}

/** @param {string} text */
function redactPersonalDetails(text) {
  // Match links first so a query or fragment containing an email is removed with the URL.
  let result = text.replace(URL_PATTERN, (url) => "[URL_REMOVED]" + (url.match(/[.,!?:;)']+$/u)?.[0] ?? ""));
  result = result.replace(EMAIL_PATTERN, "[EMAIL_REMOVED]");
  for (const [pattern, replacement] of PERSONAL_FIELDS) result = result.replace(pattern, replacement);
  let followsAddress = false;
  return result.split('\n').map(line => {
    line = line.replace(POSTAL, (code, offset, full) => {
      const prefix = full.slice(Math.max(0, offset - 120), offset).split(/[;|]/u).at(-1);
      const street = [...prefix.matchAll(STREET)].some(match => isAddress(prefix.slice(match.index)));
      return (street || (followsAddress && line.trim() === code)) && !CURRENCY.test(prefix) ? '[ID_REMOVED]' : code;
    });
    line = line.replace(PHONE_PATTERN, (phone, offset, full) =>
      CURRENCY.test(full.slice(Math.max(0, offset - 16), offset)) ? phone : '[PHONE_REMOVED]');
    line = line.replace(/\b(?:Rua|Av\.|Avenida|Travessa|Street|St\.|Ave\.|Road|Rd\.|Blvd\.|Calle|Col\.|Colonia|N[uú]mero|Piso)[ \t]+[^,;|\[\]]+/giu,
      field => isAddress(field) ? '[ADDRESS_REMOVED]' : field);
    followsAddress = line.includes('[ADDRESS_REMOVED]');
    return line;
  }).join('\n');
}

/** @param {string} field @returns {boolean} */
function isAddress(field) {
  return !/\b(?:road map|street address|piso salarial)\b/iu.test(field) || /\d/u.test(field);
}

/** @param {string} value @returns {string} */
function foldName(value) {
  return value.normalize('NFKD').replace(/\p{M}/gu, '').replace(/[’‐‑–]/gu, char => char === '’' ? "'" : '-').toLowerCase();
}

export const MAX_CONNECTIONS_BYTES = 10 * 1024 * 1024;
const MAX_COMPANIES = 150;
const MAX_COMPANY_CHARS = 80;
const RESERVED_KEYS = new Set(["__proto__", "constructor", "prototype"]);
const CSV_MAX_COLUMNS = 64;

/** @param {string} source @param {number} start @returns {Generator<string[]>} */
function* csvRecords(source, start) {
  let row = [], field = '', state = 'start';
  for (let i = start; i < source.length; i++) {
    const char = source[i];
    if (state === 'quoted') {
      if (char !== '"') field += char;
      else if (source[i + 1] === '"') { field += '"'; i++; }
      else state = 'closed';
      continue;
    }
    if (char === ',' || char === '\r' || char === '\n') {
      row.push(field);
      if (row.length > CSV_MAX_COLUMNS) throw new RangeError('connectionsInvalid');
      field = '';
      state = 'start';
      if (char === ',') continue;
      if (char === '\r' && source[i + 1] === '\n') i++;
      yield row;
      row = [];
    } else if (char === '"' && state === 'start') {
      state = 'quoted';
    } else if (char === '"' || state === 'closed') {
      throw new RangeError('connectionsInvalid');
    } else {
      state = 'plain';
      field += char;
    }
  }
  if (state === 'quoted' || row.length >= CSV_MAX_COLUMNS) throw new RangeError('connectionsInvalid');
  if (row.length || state !== 'start') yield [...row, field];
}

/** @param {string} value @returns {string} */
function companyLabel(value) {
  return value.normalize('NFKC').replace(INVISIBLE, '').trim().replace(/\s+/gu, ' ');
}

/** @param {string} value @returns {boolean} */
function safeCompany(value) {
  return value.length >= 2 && value.length <= 512 && !RESERVED_KEYS.has(value.toLowerCase()) && !/[<>@\p{Cc}\p{Cf}]/u.test(value)
    && ![...redactionMarkers(redactPersonalDetails(value))].length;
}

/**
 * Aggregate the LinkedIn export in memory. Only count the Company column, excluding
 * contact details and labels that echo a contact's name. The original rows are not returned.
 * @param {string} source @returns {Record<string, number>}
 */
export function parseConnectionsCsv(source) {
  if (typeof source !== 'string') throw new TypeError('connectionsInvalid');
  if (source.length > MAX_CONNECTIONS_BYTES || new TextEncoder().encode(source).byteLength > MAX_CONNECTIONS_BYTES) {
    throw new RangeError('connectionsSize');
  }
  if (source.includes('\0')) throw new RangeError('connectionsInvalid');
  const preamble = /[^\r\n]*(?:\r\n|\n|\r|$)/gy;
  preamble.lastIndex = source.startsWith('\uFEFF') ? 1 : 0;
  for (let i = 0; i < 10 && preamble.lastIndex < source.length; i++) {
    const line = preamble.exec(source);
    if (!line || !/company/i.test(line[0]) || !/first name/i.test(line[0])) continue;
    const records = csvRecords(source, line.index);
    const columns = records.next().value?.map(cell => cell.trim().toLowerCase());
    if (!columns || !['first name', 'last name', 'company'].every(name => columns.includes(name))) continue;
    if (new Set(columns).size !== columns.length) throw new RangeError('connectionsInvalid');
    const counts = new Map();
    const companyColumn = columns.indexOf('company');
    const nameColumns = [columns.indexOf('first name'), columns.indexOf('last name')];
    for (const row of records) {
      if (row.every(cell => !cell.trim())) continue;
      if (row.length !== columns.length) throw new RangeError('connectionsInvalid');
      const label = companyLabel(row[companyColumn]);
      if (!safeCompany(label)) continue;
      const folded = foldName(label);
      const tokens = folded.split(/[^\p{L}\p{M}\p{N}]+/u);
      if (nameColumns.some(index => {
        const name = foldName(companyLabel(row[index]));
        return name && (folded === name || (name.length >= 3 && tokens.includes(name)));
      })) continue;
      const company = Array.from(label).slice(0, MAX_COMPANY_CHARS).join('').trimEnd();
      if (safeCompany(company)) counts.set(company, (counts.get(company) ?? 0) + 1);
    }
    return Object.fromEntries([...counts].sort((a, b) => b[1] - a[1]).slice(0, MAX_COMPANIES));
  }
  throw new RangeError('connectionsInvalid');
}

/** @param {File} file @returns {Promise<Record<string, number>>} */
export async function readConnectionsFile(file) {
  if (file.size > MAX_CONNECTIONS_BYTES) throw new RangeError('connectionsSize');
  if (!/\.csv$/iu.test(file.name)) throw new RangeError('connectionsInvalid');
  const bytes = await file.arrayBuffer();
  if (bytes.byteLength > MAX_CONNECTIONS_BYTES) throw new RangeError('connectionsSize');
  let source;
  try { source = new TextDecoder('utf-8', {fatal: true}).decode(bytes); }
  catch { throw new RangeError('connectionsInvalid'); }
  return parseConnectionsCsv(source);
}

const LOCALE_OFFSETS = new Map([["en-US", -5], ["pt-BR", -3], ["es-MX", -6]]);
const CHANNELS = new Set(["telegram", "email", "none"]);
const PRESETS = new Set(['auto_resume', 'support_sre', 'software_eng', 'cybersecurity', 'general_remote']);

/** @param {number} value @param {number} min @param {number} max @returns {boolean} */
function isIntegerInRange(value, min, max = Number.MAX_SAFE_INTEGER) {
  return Number.isSafeInteger(value) && value >= min && value <= max;
}

/** @param {Record<string, number>} counts @returns {Record<string, number>} */
function validateCompanyCounts(counts) {
  if (!counts || ![Object.prototype, null].includes(Object.getPrototypeOf(counts))) throw new TypeError('connectionsInvalid');
  const entries = Object.entries(counts);
  if (entries.length > MAX_COMPANIES || entries.some(([name, count]) => !safeCompany(name) ||
    Array.from(name).length > MAX_COMPANY_CHARS || name !== companyLabel(name) || !isIntegerInRange(count, 1))) {
    throw new RangeError('connectionsInvalid');
  }
  return Object.fromEntries(entries);
}

function normalizedKey(value) {
  return value.trim().replace(/\s+/gu, " ").toLowerCase().normalize("NFC");
}

function parseSkills(skills) {
  const experience = new Map();
  for (const [index, rawLine] of skills.split(/\r\n?|\n/u).entries()) {
    const line = rawLine.trim();
    if (!line) continue;
    const [label, rawYears, ...extra] = line.split("=");
    const skill = normalizedKey(label);
    const value = rawYears?.trim() ?? "";
    const years = Number(value);
    if (!skill || /\p{Cc}/u.test(skill) || extra.length || !/^\d+$/u.test(value) || !Number.isSafeInteger(years)) {
      throw new RangeError(`Invalid skill and years on line ${index + 1}`);
    }
    if (RESERVED_KEYS.has(skill) || experience.has(skill)) {
      throw new RangeError(`Duplicate or reserved skill on line ${index + 1}`);
    }
    experience.set(skill, years);
  }
  return Object.fromEntries(experience);
}

/**
 * Make the user_profile.json object from manually entered preferences. Only the supported
 * profile fields are returned. This neither reads résumé text nor accepts notification credentials.
 * Titles and skills are normalized to lower case; invalid skill entries throw with a line number.
 * @param {{titles?: string, region?: string, language?: string, skills?: string, channel?: string,
 *   schedule?: '1x'|'2x'|'4x'|'12x', utcOffset?: number, careerPreset?: string, minFitPercent?: number,
 *   maxJobAgeDays?: number, minSalaryBrl?: number, minSalaryUsd?: number, startHour?: number,
 *   endHour?: number, seniorOnly?: boolean, networkConnections?: Record<string, number>}} input
 * @returns {object}
 */
export function makeProfile({ titles = "", region = "", language = "en-US", skills = "", channel = "telegram",
  schedule = "1x", utcOffset = LOCALE_OFFSETS.get(language), careerPreset = 'auto_resume', minFitPercent = 40,
  maxJobAgeDays = 30, minSalaryBrl = 0, minSalaryUsd = 0, startHour = 6, endHour = 22,
  seniorOnly = true, networkConnections = {} } = {}) {
  if ([titles, region, language, skills, channel].some((value) => typeof value !== "string")) {
    throw new TypeError("Expected string profile fields");
  }
  if (!LOCALE_OFFSETS.has(language)) throw new RangeError("Unsupported profile language");
  if (!CHANNELS.has(channel)) throw new RangeError("Unsupported notification channel");
  if (!["1x", "2x", "4x", "12x"].includes(schedule)) throw new RangeError("Unsupported scan frequency");
  if (typeof utcOffset !== 'number' || !Number.isInteger(utcOffset * 4) || utcOffset < -12 || utcOffset > 14) {
    throw new RangeError("Unsupported UTC offset");
  }
  if (!PRESETS.has(careerPreset) || !isIntegerInRange(minFitPercent, 10, 95) || !isIntegerInRange(maxJobAgeDays, 1, 90)
    || !isIntegerInRange(minSalaryBrl, 0) || !isIntegerInRange(minSalaryUsd, 0)
    || !isIntegerInRange(startHour, 0, 23) || !isIntegerInRange(endHour, 0, 23) || typeof seniorOnly !== 'boolean') {
    throw new RangeError('badFilters');
  }
  return {
    target_titles: [...new Set(titles.split(",").map(normalizedKey).filter(Boolean))],
    target_region: region.trim() || "Worldwide",
    language,
    experience_years: parseSkills(skills),
    notification_channel: channel,
    career_preset: careerPreset,
    gemini_opt_in: false,
    frequency: schedule,
    schedule,
    min_fit_percent: minFitPercent,
    max_job_age_days: maxJobAgeDays,
    min_salary_brl: minSalaryBrl,
    min_salary_usd: minSalaryUsd,
    utc_offset: utcOffset,
    start_hour: startHour,
    end_hour: endHour,
    senior_only: seniorOnly,
    network_connections: validateCompanyCounts(networkConnections),
  };
}
