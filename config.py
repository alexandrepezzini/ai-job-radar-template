import re
import json
from collections.abc import Iterable, Mapping
from pathlib import Path

from ats_registry import load_registry, valid_slug
from core_setup import extract_recent_roles, infer_experience_and_skills, parse_utc_offset

PROTO = "https://"

MIN_FIT_PERCENT = 40
MIN_SALARY_BRL = 0
MIN_SALARY_USD = 0
MAX_JOB_AGE_DAYS = 30
MAX_WORKERS = 8
MAX_TELEGRAM_JOB_MESSAGES = 20

LOCAL_UTC_OFFSET = -3.0
ALLOWED_START_HOUR = 6
ALLOWED_END_HOUR = 22
SEEN_JOBS_PATH = "seen_jobs.json"

# Prefer these IDs only when Gemini lists them as stable generateContent models.
# Prefer current, stable models that support structured résumé output.
GEMINI_RESUME_MODEL_PREFERENCES = (
    "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash",
)

RESUME_PROFILE_TEXT = ""
USER_EXPERIENCE_YEARS: dict[str, int] = {}
LINKEDIN_BOOLEAN_QUERIES: list[str] = []
GUPY_SHORT_QUERIES: list[str] = []
TITLE_KEYWORDS: list[str] = []
EXCLUDE_TITLE_KEYWORDS = ["presencial", "onsite", "on-site", "hybrid", "hibrido"]
TECH_ANCHORS: list[str] = []
NETWORK_CONNECTIONS: dict[str, int] = {}
ACTIVE_PRESET = "general_remote"

_DEFAULT_PROFILE_LIMITS = (
    MIN_FIT_PERCENT, MIN_SALARY_BRL, MIN_SALARY_USD, MAX_JOB_AGE_DAYS,
    LOCAL_UTC_OFFSET, ALLOWED_START_HOUR, ALLOWED_END_HOUR,
)
_BASE_EXCLUDED_TITLES = tuple(EXCLUDE_TITLE_KEYWORDS)
_SENIOR_ONLY_EXCLUSIONS = ("junior", "jr", "intern", "estagio", "trainee", "n1", "l1", "tier 1")

CAREER_PRESETS = {
    # The resume supplies these titles and skills, not a hard-coded career filter.
    "auto_resume": {"exclude_titles": list(_BASE_EXCLUDED_TITLES), "tech_anchors": []},
    "support_sre": {
        "exclude_titles": [
            "sales",
            "vendas",
            "sdr",
            "bdr",
            "marketing",
            "recruiter",
            "rh",
            "legal",
            "presencial",
            "onsite",
            "on-site",
            "hybrid",
            "hibrido",
        ],
        "tech_anchors": [
            "api",
            "webhook",
            "sql",
            "splunk",
            "logs",
            "linux",
            "aws",
            "cloud",
            "rca",
            "root cause",
            "jira",
            "server",
            "network",
            "kubernetes",
            "docker",
        ],
    },
    "software_eng": {
        "exclude_titles": [
            "sales",
            "vendas",
            "sdr",
            "bdr",
            "marketing",
            "recruiter",
            "rh",
            "legal",
            "helpdesk",
            "presencial",
            "onsite",
            "on-site",
            "hybrid",
            "hibrido",
        ],
        "tech_anchors": [
            "python",
            "java",
            "c++",
            "c#",
            "golang",
            "rust",
            "typescript",
            "javascript",
            "react",
            "node",
            "sql",
            "postgresql",
            "aws",
            "gcp",
            "azure",
            "docker",
            "kubernetes",
            "api",
            "git",
        ],
    },
    "cybersecurity": {
        "exclude_titles": [
            "helpdesk",
            "sales",
            "vendas",
            "sdr",
            "bdr",
            "marketing",
            "recruiter",
            "rh",
            "legal",
            "presencial",
            "onsite",
            "on-site",
            "hybrid",
            "hibrido",
        ],
        "tech_anchors": [
            "security",
            "siem",
            "soar",
            "iam",
            "aws",
            "cloud",
            "linux",
            "splunk",
            "forensic",
            "incident response",
            "threat",
            "vulnerability",
            "soc",
            "csirt",
            "kubernetes",
            "network",
        ],
    },
    "general_remote": {
        "exclude_titles": ["presencial", "onsite", "on-site", "hybrid", "hibrido"],
        "tech_anchors": [],
    },
}

SKILL_WEIGHTS = {
    "support": 0.6,
    "troubleshooting": 1.0,
    "rca": 1.0,
    "escalation": 0.9,
    "jira": 0.8,
    "atlassian": 0.8,
    "splunk": 1.0,
    "logs": 0.9,
    "observability": 0.8,
    "rest api": 1.0,
    "api": 0.9,
    "webhook": 0.8,
    "sql": 1.0,
    "oracle": 0.8,
    "sql server": 0.8,
    "linux": 1.0,
    "dns": 0.7,
    "ssl": 0.7,
    "networking": 0.8,
    "aws": 0.9,
    "cloud": 0.6,
    "security": 0.8,
    "incident response": 0.9,
    "forensics": 0.8,
    "siem": 0.9,
    "python": 0.9,
    "java": 0.9,
    "typescript": 0.9,
    "react": 0.9,
    "node": 0.9,
    "kubernetes": 0.9,
    "docker": 0.8,
    "terraform": 0.8,
    "ci/cd": 0.8,
}

# Equivalent names/spellings only, not tools, providers, specializations, or related work.
SKILL_SYNONYMS = {
    "kubernetes": ["k8s"],
    "aws": ["amazon web services"],
    "rest api": ["rest apis", "restful api", "restful apis", "restful"],
    "api": ["apis", "application programming interface", "application programming interfaces"],
    "webhook": ["webhooks"],
    "rca": ["root cause analysis", "root cause"],
    "security": ["cybersecurity", "cyber security"],
    "node": ["node.js", "nodejs"],
    "react": ["react.js", "reactjs"],
}

# Kept for consumers of the config; the scorer already counts each required skill once.
COMMON_TECH_REQUIREMENTS = list(SKILL_WEIGHTS.keys())


def _skill_key(skill: str) -> str:
    return " ".join(skill.casefold().split())


def skill_alias_index() -> dict[str, str]:
    return {_skill_key(alias): _skill_key(skill) for skill, aliases in SKILL_SYNONYMS.items() for alias in aliases}


def canonical_skill(skill: str, aliases: Mapping[str, str]) -> str:
    key = _skill_key(skill)
    return aliases.get(key, key)


def canonical_experience(experience: Mapping[str, int], aliases: Mapping[str, str]) -> dict[str, int]:
    merged: dict[str, int] = {}
    for skill, years in experience.items():
        key = canonical_skill(skill, aliases)
        merged[key] = max(merged.get(key, years), years)
    return merged

ALLOWED_REMOTE_LOCATIONS = [
    "brazil",
    "brasil",
    "latin america",
    "latam",
    "south america",
    "america latina",
    "global",
    "worldwide",
    "anywhere",
    "remote - global",
    "work from anywhere",
    "americas",
]
_DEFAULT_REMOTE_LOCATIONS = tuple(ALLOWED_REMOTE_LOCATIONS)

BLOCKED_LOCATIONS = [
    "us only",
    "usa only",
    "united states only",
    "must be located in the us",
    "must reside in the us",
    "uk only",
    "eu only",
    "emea only",
    "europe only",
    "canada only",
    "india only",
    "apac only",
    "only open to candidates in",
    "authorized to work in the united states",
]

VISA_BLOCK_PATTERNS = [
    r"no visa sponsorship",
    r"not sponsor visas",
    r"unable to sponsor",
    r"must have (?:us|u\.s\.|eu|uk) work authorization",
    r"us citizen(?:ship)? required",
    r"security clearance required",
]

GREENHOUSE_COMPANIES = [
    "nubank",
    "quintoandar",
    "loft",
    "creditas",
    "gympass",
    "brex",
    "deel",
    "remotecom",
    "gitlab",
    "datadog",
    "elastic",
    "splunk",
    "atlassian",
    "wizinc",
    "abnormalsecurity",
    "ninjaone",
    "neo4j",
    "databricks",
    "crowdstrike",
    "sentinelone",
    "cloudflare",
    "okta",
    "zscaler",
    "snyk",
    "rapid7",
    "tenable",
    "qualys",
    "fortinet",
    "vanta",
    "drata",
    "chainguard",
    "semgrep",
    "hashicorp",
    "confluent",
    "stripe",
    "adyen",
    "ebanx",
    "dlocal",
    "newrelic",
    "pagerduty",
    "grafana",
    "mongodb",
    "snowflake",
    "auth0",
    "cyberark",
    "retool",
    "posthog",
    "supabase",
    "vercel",
    "zendesk",
    "monday",
    "asana",
    "clickup",
    "intercom",
    "airtable",
    "mixpanel",
    "amplitude",
    "fivetran",
    "dbtlabs",
    "digitalocean",
    "automattic",
    "fastly",
    "pipefy",
    "jetbrains",
    "twilio",
    "hubspot",
    "thoughtworks",
    "canonical",
    "customerio",
]

LEVER_COMPANIES = ["netflix", "deel", "pipefy", "ifood", "neon", "tempest", "biocatch", "weloglobal"]
ASHBY_COMPANIES = ["sardine", "wiz", "glean", "deel", "linear", "supabase"]
SMARTRECRUITERS_COMPANIES = ["wise", "accenture", "gft"]

WORKDAY_ENDPOINTS = [
    {
        "company": "Kyndryl",
        "url": PROTO
        + ".".join(["kyndryl", "wd5", "myworkdayjobs", "com"])
        + "/wday/cxs/kyndryl/KyndrylProfessionalCareers/jobs",
        "base": PROTO + ".".join(["kyndryl", "wd5", "myworkdayjobs", "com"]) + "/en-US/KyndrylProfessionalCareers",
    },
    # The former ServiceNow endpoint returns HTTP 422; no replacement has been verified.
    {
        "company": "Palo Alto Networks",
        "url": PROTO
        + ".".join(["paloaltonetworks", "wd5", "myworkdayjobs", "com"])
        + "/wday/cxs/paloaltonetworks/panwexternalcareers/jobs",
        "base": PROTO + ".".join(["paloaltonetworks", "wd5", "myworkdayjobs", "com"]) + "/en-US/panwexternalcareers",
    },
]

USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
]

DIRECT_CAREER_URLS = [
    {"company": "Atlassian", "url": PROTO + ".".join(["www", "atlassian", "com"]) + "/company/careers/all-jobs"},
    {"company": "Cloudflare", "url": PROTO + ".".join(["www", "cloudflare", "com"]) + "/careers/jobs/"},
    {"company": "CrowdStrike", "url": PROTO + ".".join(["www", "crowdstrike", "com"]) + "/careers/"},
    {"company": "Datadog", "url": PROTO + ".".join(["careers", "datadoghq", "com"]) + "/all-jobs/"},
    {"company": "Elastic", "url": PROTO + ".".join(["www", "elastic", "co"]) + "/about/careers/"},
]

TZ_OFFSETS = {
    "UTC": 0,
    "GMT": 0,
    "BST": 1,
    "CET": 1,
    "CEST": 2,
    "EET": 2,
    "EEST": 3,
    "BRT": -3,
    "ART": -3,
    "EST": -5,
    "EDT": -4,
    "CST": -6,
    "CDT": -5,
    "MST": -7,
    "MDT": -6,
    "PST": -8,
    "PDT": -7,
    "IST": 5.5,
    "JST": 9,
}


def _merged(base: list[str], extra: list[str]) -> list[str]:
    return list(dict.fromkeys([*base, *extra]))


def _effective_ats_boards(registry: dict[str, list[str]], network_slugs: list[str]) -> dict[str, list[str]]:
    return {
        "greenhouse": _merged(GREENHOUSE_COMPANIES, registry.get("greenhouse", []) + network_slugs),
        "lever": _merged(LEVER_COMPANIES, registry.get("lever", [])),
        "ashby": _merged(ASHBY_COMPANIES, registry.get("ashby", [])),
    }


ATS_BOARDS = _effective_ats_boards({}, [])


def title_rejection_reason(title: str) -> str | None:
    """Apply the title-only portion of the monitor's mandatory filters."""
    lower_title = title.lower()
    for bad in EXCLUDE_TITLE_KEYWORDS:
        if not bad:
            continue
        pattern = (
            r"\b" + re.escape(bad) + r"\b"
            if bad[0].isalnum()
            else r"(?:^|[^a-z0-9])" + re.escape(bad) + r"(?:$|[^a-z0-9])"
        )
        if bad == "hybrid":
            pattern = r"\bhybrid\b(?!\s+cloud\b)"
        if re.search(pattern, lower_title):
            return f"Blocked: {bad}"
    if not any(keyword in lower_title for keyword in TITLE_KEYWORDS):
        return "Outside target role scope"
    return None


GUPY_QUERY_LIMIT = 8
# Match a role family in either language, then search its short English and Brazilian terms.
_GUPY_ROLE_TERMS = (
    (r"support|suporte|sustentação|sustentacao|help\s?desk", "technical support", "suporte técnico"),
    (r"implementation|implantação|implantacao|implementação|implementacao", "implementation", "implantação"),
    (r"security|cybersecurity|cibersegurança|ciberseguranca|segurança|seguranca|secops|soc",
     "cybersecurity", "segurança da informação"),
    (r"site reliability|reliability engineer|confiabilidade|sre", "sre", "engenharia de confiabilidade"),
    (r"platform|plataforma", "platform engineering", "engenharia de plataforma"),
    (r"software|developer|desenvolvedora?|desenvolvimento|programadora?", "software engineer", "desenvolvimento"),
    (r"data|dados", "data", "dados"),
    (r"devops", "devops", "engenharia devops"),
    (r"cloud|nuvem", "cloud", "nuvem"),
    (r"quality assurance|qualidade|qa", "quality assurance", "qualidade de software"),
    (r"customer success|sucesso do cliente", "customer success", "sucesso do cliente"),
    (r"product manager|product management|gestão de produto|gerente de produto", "product manager", "produto"),
)
_GUPY_TITLE_MODIFIERS = re.compile(
    r"\b(?:senior|sênior|sr\.?|lead|staff|principal|junior|júnior|jr\.?|pleno|remoto|remote)\b",
)


def gupy_search_terms(role_titles: Iterable[str]) -> list[str]:
    """Use distinct role phrases and bilingual variants, not fragments from the first title."""
    phrases: dict[str, None] = {}
    variants: dict[str, None] = {}
    for title in role_titles:
        title = " ".join(_GUPY_TITLE_MODIFIERS.sub(" ", title.lower()).strip(" .,-").split())
        if not title or len(title) > 80 or not any(char.isalpha() for char in title):
            continue
        phrases.setdefault(title, None)
        for pattern, english, portuguese in _GUPY_ROLE_TERMS:
            if re.search(rf"\b(?:{pattern})\b", title):
                variants.setdefault(english, None)
                variants.setdefault(portuguese, None)
                break  # One family per title leaves room for other profile roles.
    # Reserve room for variants but never repeat a phrase already selected.
    primary = list(phrases)[:GUPY_QUERY_LIMIT // 2]
    return list(dict.fromkeys([*primary, *variants, *phrases]))[:GUPY_QUERY_LIMIT]


def load_runtime_profile(profile_path: str = "user_profile.json") -> dict:
    global ATS_BOARDS, NETWORK_CONNECTIONS
    global TITLE_KEYWORDS, USER_EXPERIENCE_YEARS, ALLOWED_REMOTE_LOCATIONS
    global ACTIVE_PRESET, EXCLUDE_TITLE_KEYWORDS, TECH_ANCHORS, RESUME_PROFILE_TEXT
    global MIN_FIT_PERCENT, MIN_SALARY_BRL, MIN_SALARY_USD, MAX_JOB_AGE_DAYS
    global LOCAL_UTC_OFFSET, ALLOWED_START_HOUR, ALLOWED_END_HOUR
    global LINKEDIN_BOOLEAN_QUERIES, GUPY_SHORT_QUERIES

    path = Path(profile_path)
    try:
        prof = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        prof = {}
    try:
        resume = path.with_name("sanitized_resume.md").read_text(encoding="utf-8")
    except FileNotFoundError:
        resume = ""

    fit, brl, usd, age, offset, start, end = _DEFAULT_PROFILE_LIMITS
    limits = (
        int(prof.get("min_fit_percent", fit)), int(prof.get("min_salary_brl", brl)),
        int(prof.get("min_salary_usd", usd)), int(prof.get("max_job_age_days", age)),
        parse_utc_offset(prof.get("utc_offset", offset)), int(prof.get("start_hour", start)),
        int(prof.get("end_hour", end)),
    )
    preset_key = prof.get("career_preset", "general_remote")
    if preset_key not in CAREER_PRESETS:
        preset_key = "general_remote"
    preset = CAREER_PRESETS[preset_key]
    titles = prof.get("target_titles", [])
    experience = prof.get("experience_years") or {}
    if preset_key == "auto_resume":
        # Inference fills missing fields, never overrides edited titles or skills.
        if "target_titles" not in prof:
            titles = extract_recent_roles(resume)
        if "experience_years" not in prof:
            experience = infer_experience_and_skills(resume)

    titles = [t.strip().lower() for t in titles if t.strip()]
    connections = dict(prof.get("network_connections") or {})
    network_slugs = [re.sub(r"[^a-z0-9]", "", name.lower()) for name in connections]
    boards = _effective_ats_boards(load_registry(), [s for s in network_slugs if len(s) >= 3 and valid_slug(s)])
    excluded = list(preset["exclude_titles"])
    if prof and prof.get("senior_only", True):
        excluded.extend(_SENIOR_ONLY_EXCLUSIONS)
    region = prof.get("target_region")
    locations = [region.lower()] if region else []

    # Publish fresh effective settings. No value defaults to the previous profile.
    (
        MIN_FIT_PERCENT, MIN_SALARY_BRL, MIN_SALARY_USD, MAX_JOB_AGE_DAYS,
        LOCAL_UTC_OFFSET, ALLOWED_START_HOUR, ALLOWED_END_HOUR,
    ) = limits
    ATS_BOARDS, NETWORK_CONNECTIONS = boards, connections
    ACTIVE_PRESET, EXCLUDE_TITLE_KEYWORDS, TECH_ANCHORS = preset_key, excluded, list(preset["tech_anchors"])
    TITLE_KEYWORDS, USER_EXPERIENCE_YEARS, RESUME_PROFILE_TEXT = (
        titles, canonical_experience(experience, skill_alias_index()), resume,
    )
    ALLOWED_REMOTE_LOCATIONS = list(dict.fromkeys([*locations, *_DEFAULT_REMOTE_LOCATIONS]))
    LINKEDIN_BOOLEAN_QUERIES = [" OR ".join(f'"{t.title()}"' for t in titles[:4])] if titles else []
    GUPY_SHORT_QUERIES = gupy_search_terms(titles)
    return prof
