const URL_PATTERN = /(?<![\p{L}\p{M}\p{N}_.@/-])(?:https?:\/\/|(?:mailto|tel):|\/\/|www\.|(?:[\w-]+\.)*(?:linkedin\.com|github\.com|gitlab\.com)\/)[^\s<>\[\]{}"]+/giu;
const EMAIL_PATTERN = /(?<![\p{L}\p{M}\p{N}_.+%'-])[\p{L}\p{M}\p{N}_.+%'-]+@[\p{L}\p{M}\p{N}-]+(?:\.[\p{L}\p{M}\p{N}-]+)+/giu;
const PHONE_PATTERN = /(?<![\p{L}\p{N}_.+])(?:\+?\d{1,3}[ .\u00a0-]?)?(?:\(\d{2,3}\)|\d{2,3})[ .\u00a0-]?\d{3,5}[ .\u00a0-]?\d{4}(?![\p{L}\p{N}_]|[.,]\d)/gu;
const PERSONAL_FIELDS = [
  [/^(?<label>[ \t]*(?:full name|name|nome completo|nome|nombre completo|nombre)[ \t]*:[ \t]*)\S[^\r\n]*/gim,
    "$<label>[NAME_REMOVED]"],
  [/^(?<label>[ \t]*(?:address|endere[çc]o|direcci[óo]n)[ \t]*:[ \t]*)\S[^\r\n]*/gim,
    "$<label>[ADDRESS_REMOVED]"],
  [/\b(date of birth|data de nascimento|fecha de nacimiento|nascimento|dob)([ \t]*:[ \t]*)[^\s;|][^;|\r\n]*/gi,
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
const REDACTION_MARKERS = /\[(?:URL|EMAIL|NAME|ADDRESS|DOB|ID|PHONE)_REMOVED\]/gu;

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
  const clean = text.replace(/\r\n?/gu, "\n")
    .replace(/^[ \t]*exported_from_atlassian_cloud[ \t]*(?:\n|$)/gim, removeMetadata)
    .replace(EXPORT_MARKER, removeMetadata)
    .replace(EXPORT_FOOTER, removeMetadata);
  const normalized = isPdf ? clean.replace(/\n(?:[^\S\n]*\n)+/gu, "\n") : clean;
  return { text: redactPersonalDetails(normalized.slice(0, maxChars)), metadataRemoved };
}

/**
 * Redact common contact details, identifiers and links in plain text, in memory only.
 * Best effort: not anonymization, HTML sanitization, or parity with the Python redactor.
 * Names without labels, unusual formats, and contextual identifiers may remain. Review before sharing.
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
  return result.replace(PHONE_PATTERN, (phone, offset, full) => {
    const prefix = full.slice(Math.max(0, offset - 16), offset);
    // Avoid treating large salary amounts as telephone numbers.
    return /(?:[$€£]|\b(?:USD|BRL|MXN|EUR|GBP)\b)[ \t]*$/i.test(prefix) ? phone : "[PHONE_REMOVED]";
  });
}

const LOCALE_OFFSETS = new Map([["en-US", -5], ["pt-BR", -3], ["es-MX", -6]]);
const CHANNELS = new Set(["telegram", "email", "none"]);
const RESERVED_SKILLS = new Set(["__proto__", "constructor", "prototype"]);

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
    if (RESERVED_SKILLS.has(skill) || experience.has(skill)) {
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
 *   schedule?: '1x'|'2x'|'4x'|'12x', utcOffset?: number}} input
 * @returns {object}
 */
export function makeProfile({ titles = "", region = "", language = "en-US", skills = "", channel = "telegram",
  schedule = "1x", utcOffset = LOCALE_OFFSETS.get(language) } = {}) {
  if ([titles, region, language, skills, channel].some((value) => typeof value !== "string")) {
    throw new TypeError("Expected string profile fields");
  }
  if (!LOCALE_OFFSETS.has(language)) throw new RangeError("Unsupported profile language");
  if (!CHANNELS.has(channel)) throw new RangeError("Unsupported notification channel");
  if (!["1x", "2x", "4x", "12x"].includes(schedule)) throw new RangeError("Unsupported scan frequency");
  if (typeof utcOffset !== 'number' || !Number.isInteger(utcOffset * 4) || utcOffset < -12 || utcOffset > 14) {
    throw new RangeError("Unsupported UTC offset");
  }
  return {
    target_titles: [...new Set(titles.split(",").map(normalizedKey).filter(Boolean))],
    target_region: region.trim() || "Worldwide",
    language,
    experience_years: parseSkills(skills),
    notification_channel: channel,
    career_preset: "general_remote",
    gemini_opt_in: false,
    frequency: schedule,
    schedule,
    min_fit_percent: 40,
    max_job_age_days: 30,
    min_salary_brl: 0,
    min_salary_usd: 0,
    utc_offset: utcOffset,
    start_hour: 6,
    end_hour: 22,
    senior_only: true,
    network_connections: {},
  };
}
