import os, re, json

PROTO = "https://"

MIN_FIT_PERCENT = 40
MIN_SALARY_BRL = 0
MIN_SALARY_USD = 0
MAX_JOB_AGE_DAYS = 30
MAX_WORKERS = 8

LOCAL_UTC_OFFSET = -3
ALLOWED_START_HOUR = 6
ALLOWED_END_HOUR = 22
SEEN_JOBS_PATH = "seen_jobs.json"

RESUME_PROFILE_TEXT = ""
USER_EXPERIENCE_YEARS = {}
LINKEDIN_BOOLEAN_QUERIES = []
GUPY_SHORT_QUERIES = []
TITLE_KEYWORDS = []
EXCLUDE_TITLE_KEYWORDS = ["presencial", "onsite", "on-site", "hybrid", "hibrido"]
TECH_ANCHORS = []
NETWORK_CONNECTIONS = {}
ACTIVE_PRESET = "general_remote"

CAREER_PRESETS = {
    "support_sre": {
        "exclude_titles": ["sales", "vendas", "sdr", "bdr", "marketing", "recruiter", "rh", "legal", "presencial", "onsite", "on-site", "hybrid", "hibrido"],
        "tech_anchors": ["api", "webhook", "sql", "splunk", "logs", "linux", "aws", "cloud", "rca", "root cause", "jira", "server", "network", "kubernetes", "docker"],
    },
    "software_eng": {
        "exclude_titles": ["sales", "vendas", "sdr", "bdr", "marketing", "recruiter", "rh", "legal", "helpdesk", "presencial", "onsite", "on-site", "hybrid", "hibrido"],
        "tech_anchors": ["python", "java", "c++", "c#", "golang", "rust", "typescript", "javascript", "react", "node", "sql", "postgresql", "aws", "gcp", "azure", "docker", "kubernetes", "api", "git"],
    },
    "cybersecurity": {
        "exclude_titles": ["helpdesk", "sales", "vendas", "sdr", "bdr", "marketing", "recruiter", "rh", "legal", "presencial", "onsite", "on-site", "hybrid", "hibrido"],
        "tech_anchors": ["security", "siem", "soar", "iam", "aws", "cloud", "linux", "splunk", "forensic", "incident response", "threat", "vulnerability", "soc", "csirt", "kubernetes", "network"],
    },
    "general_remote": {
        "exclude_titles": ["presencial", "onsite", "on-site", "hybrid", "hibrido"],
        "tech_anchors": [],
    },
}

SKILL_WEIGHTS = {
    "support": 0.6, "troubleshooting": 1.0, "rca": 1.0, "root cause": 1.0, "escalation": 0.9,
    "jira": 0.8, "atlassian": 0.8, "splunk": 1.0, "logs": 0.9, "observability": 0.8,
    "rest api": 1.0, "api": 0.9, "webhook": 0.8, "sql": 1.0, "oracle": 0.8, "sql server": 0.8,
    "linux": 1.0, "dns": 0.7, "ssl": 0.7, "networking": 0.8, "aws": 0.9, "cloud": 0.6,
    "security": 0.8, "incident response": 0.9, "forensics": 0.8, "siem": 0.9,
    "python": 0.9, "java": 0.9, "typescript": 0.9, "react": 0.9, "node": 0.9,
    "kubernetes": 0.9, "docker": 0.8, "terraform": 0.8, "ci/cd": 0.8,
}

SKILL_SYNONYMS = {
    "kubernetes": ["k8s", "eks", "aks", "gke", "container orchestration"],
    "observability": ["splunk", "datadog", "grafana", "prometheus", "new relic", "telemetry"],
    "ci/cd": ["github actions", "gitlab ci", "jenkins", "circleci", "continuous integration"],
    "rest api": ["restful", "apis", "graphql", "webhooks", "json"],
    "rca": ["root cause analysis", "post-mortem", "postmortem", "incident investigation"],
    "cloud": ["aws", "azure", "gcp", "google cloud", "cloud infrastructure"],
    "security": ["cybersecurity", "infosec", "cloud security", "secops", "appsec"],
}

COMMON_TECH_REQUIREMENTS = list(SKILL_WEIGHTS.keys())

ALLOWED_REMOTE_LOCATIONS = [
    "brazil", "brasil", "latin america", "latam", "south america",
    "america latina", "global", "worldwide", "anywhere",
    "remote - global", "work from anywhere", "americas",
]

BLOCKED_LOCATIONS = [
    "us only", "usa only", "united states only", "must be located in the us",
    "must reside in the us", "uk only", "eu only", "emea only", "europe only",
    "canada only", "india only", "apac only", "only open to candidates in",
    "authorized to work in the united states",
]

VISA_BLOCK_PATTERNS = [
    r"no visa sponsorship", r"not sponsor visas", r"unable to sponsor",
    r"must have (?:us|u\.s\.|eu|uk) work authorization",
    r"us citizen(?:ship)? required", r"security clearance required",
]

EMPRESAS_GREENHOUSE = [
    "nubank", "quintoandar", "loft", "creditas", "gympass", "brex", "deel", "remotecom",
    "gitlab", "datadog", "elastic", "splunk", "atlassian", "wizinc", "abnormalsecurity",
    "ninjaone", "neo4j", "databricks", "crowdstrike", "sentinelone", "cloudflare",
    "okta", "zscaler", "snyk", "rapid7", "tenable", "qualys", "fortinet", "vanta",
    "drata", "chainguard", "semgrep", "hashicorp", "confluent", "stripe", "adyen",
    "ebanx", "dlocal", "newrelic", "pagerduty", "grafana", "mongodb", "snowflake",
    "auth0", "cyberark", "retool", "posthog", "supabase", "vercel", "zendesk",
    "monday", "asana", "clickup", "intercom", "airtable", "mixpanel", "amplitude",
    "fivetran", "dbtlabs", "digitalocean", "automattic", "fastly", "pipefy",
    "jetbrains", "twilio", "hubspot", "thoughtworks", "canonical", "customerio",
]

EMPRESAS_LEVER = ["netflix", "deel", "pipefy", "ifood", "neon", "tempest", "biocatch", "weloglobal"]
EMPRESAS_ASHBY = ["sardine", "wiz", "glean", "deel", "linear", "supabase"]
EMPRESAS_SMARTRECRUITERS = ["wise", "accenture", "gft"]

WORKDAY_ENDPOINTS = [
    {"company": "Kyndryl", "url": PROTO + ".".join(["kyndryl", "wd5", "myworkdayjobs", "com"]) + "/wday/cxs/kyndryl/KyndrylProfessionalCareers/jobs", "base": PROTO + ".".join(["kyndryl", "wd5", "myworkdayjobs", "com"]) + "/en-US/KyndrylProfessionalCareers"},
    {"company": "ServiceNow", "url": PROTO + ".".join(["servicenow", "wd1", "myworkdayjobs", "com"]) + "/wday/cxs/servicenow/Careers/jobs", "base": PROTO + ".".join(["servicenow", "wd1", "myworkdayjobs", "com"]) + "/en-US/Careers"},
    {"company": "Palo Alto Networks", "url": PROTO + ".".join(["paloaltonetworks", "wd1", "myworkdayjobs", "com"]) + "/wday/cxs/paloaltonetworks/PANW_Careers/jobs", "base": PROTO + ".".join(["paloaltonetworks", "wd1", "myworkdayjobs", "com"]) + "/en-US/PANW_Careers"},
]

USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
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
    "UTC": 0, "GMT": 0, "BST": 1, "CET": 1, "CEST": 2, "EET": 2, "EEST": 3,
    "BRT": -3, "ART": -3, "EST": -5, "EDT": -4, "CST": -6, "CDT": -5,
    "MST": -7, "MDT": -6, "PST": -8, "PDT": -7, "IST": 5.5, "JST": 9,
}

def load_runtime_profile(profile_path: str = "user_profile.json") -> dict:
    global TITLE_KEYWORDS, USER_EXPERIENCE_YEARS, ALLOWED_REMOTE_LOCATIONS
    global ACTIVE_PRESET, EXCLUDE_TITLE_KEYWORDS, TECH_ANCHORS, RESUME_PROFILE_TEXT
    global MIN_FIT_PERCENT, MIN_SALARY_BRL, MIN_SALARY_USD, MAX_JOB_AGE_DAYS
    global LOCAL_UTC_OFFSET, ALLOWED_START_HOUR, ALLOWED_END_HOUR
    global LINKEDIN_BOOLEAN_QUERIES, GUPY_SHORT_QUERIES

    if os.path.exists("sanitized_resume.md"):
        with open("sanitized_resume.md", encoding="utf-8") as f:
            RESUME_PROFILE_TEXT = f.read()

    if not os.path.exists(profile_path):
        return {}
    with open(profile_path, encoding="utf-8") as f:
        prof = json.load(f)

    MIN_FIT_PERCENT = int(prof.get("min_fit_percent", MIN_FIT_PERCENT))
    MIN_SALARY_BRL = int(prof.get("min_salary_brl", MIN_SALARY_BRL))
    MIN_SALARY_USD = int(prof.get("min_salary_usd", MIN_SALARY_USD))
    MAX_JOB_AGE_DAYS = int(prof.get("max_job_age_days", MAX_JOB_AGE_DAYS))
    LOCAL_UTC_OFFSET = int(prof.get("utc_offset", LOCAL_UTC_OFFSET))
    ALLOWED_START_HOUR = int(prof.get("start_hour", ALLOWED_START_HOUR))
    ALLOWED_END_HOUR = int(prof.get("end_hour", ALLOWED_END_HOUR))

    preset_key = prof.get("career_preset", "general_remote")
    if preset_key in CAREER_PRESETS:
        ACTIVE_PRESET = preset_key
        EXCLUDE_TITLE_KEYWORDS = list(CAREER_PRESETS[preset_key]["exclude_titles"])
        TECH_ANCHORS = list(CAREER_PRESETS[preset_key]["tech_anchors"])

    if prof.get("senior_only", True):
        EXCLUDE_TITLE_KEYWORDS.extend(["junior", "jr", "intern", "estagio", "trainee", "n1", "l1", "tier 1"])

    titles = [t.strip().lower() for t in prof.get("target_titles", []) if t.strip()]
    if titles:
        TITLE_KEYWORDS = list(titles)
        LINKEDIN_BOOLEAN_QUERIES = [" OR ".join(f'"{t.title()}"' for t in titles[:4])]
        GUPY_SHORT_QUERIES = list(dict.fromkeys([w for t in titles for w in re.findall(r"[a-zA-Z]{4,}", t)]))[:6]

    if prof.get("experience_years"):
        USER_EXPERIENCE_YEARS = dict(prof["experience_years"])
    if prof.get("target_region"):
        ALLOWED_REMOTE_LOCATIONS = list(dict.fromkeys([prof["target_region"].lower()] + ALLOWED_REMOTE_LOCATIONS))
    
    global NETWORK_CONNECTIONS
    if prof.get("network_connections"):
        NETWORK_CONNECTIONS = dict(prof["network_connections"])
    for comp_name in NETWORK_CONNECTIONS:
        slug = re.sub(r"[^a-z0-9]", "", comp_name.lower())
        if len(slug) >= 3 and slug not in EMPRESAS_GREENHOUSE:
            EMPRESAS_GREENHOUSE.append(slug)
    return prof