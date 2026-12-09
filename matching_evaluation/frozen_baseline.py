"""Frozen scoring definitions from Git commit 8851553bddf99fffea70f6c1428bdd863347972e.

Only definitions selected by the offline evaluation are included. The lexical
multiplier and per-profile inputs are explicit so both modes share one scorer
without importing the production configuration or monitor.
"""

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Mapping
from functools import lru_cache

SOURCE_COMMIT = "8851553bddf99fffea70f6c1428bdd863347972e"


type LexicalScorer = Callable[[str, str], float]


# Frozen from config.py.


MIN_FIT_PERCENT = 40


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


# Frozen from job_monitor.py.


def _normalized_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


def lexical_posting_text(title: str, description: str | None) -> str:
    return f"{title}\n{' '.join((description or '').split())}"


def _has_phrase(text: str, phrase: str) -> bool:
    return bool(phrase and re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text))


def compute_lexical_overlap(d1: str, d2: str, *, multiplier: float = 1.8) -> float:
    """Score unigram/bigram overlap with the existing normalized BM25-style formula."""
    def tokenize(txt: str) -> list[str]:
        uni = re.findall(r"[a-z0-9+#.-]{2,}", txt.lower())
        return uni + [f"{uni[i]}_{uni[i + 1]}" for i in range(len(uni) - 1)]

    t1, t2 = tokenize(d1), tokenize(d2)
    if not t1 or not t2:
        return 0.0
    c1, c2 = Counter(t1), Counter(t2)
    avgdl, k1, b = (len(t1) + len(t2)) / 2.0, 1.5, 0.75
    score = max_possible = 0.0
    for term, qf in c1.items():
        idf = math.log(1.0 + (2.0 - (1 if term in c2 else 0) + 0.5) / ((1 if term in c2 else 0) + 0.5))
        max_possible += idf * ((qf * (k1 + 1.0)) / (qf + k1))
        if term in c2:
            tf = c2[term]
            score += idf * ((tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * (len(t2) / avgdl))))
    return min(1.0, (score / max_possible) * multiplier) if max_possible > 0 else 0.0


_AMBIGUOUS_SKILLS = {
    "r": ("R programming", "R language", "R developer", "R and Python", "Python and R"),
    "c": ("C programming", "C language", "C developer", "embedded C", "C and C++"),
    "go": ("Go programming", "Go language", "Go developer", "Golang", "Go and Python", "Python and Go"),
    "support": ("technical support", "support engineer", "support analyst", "application support", "IT support"),
    "cloud": ("cloud computing", "cloud infrastructure", "cloud platform", "cloud security", "cloud engineer"),
    "logs": ("log analysis", "logging", "analyze logs", "analyse logs", "application logs", "system logs"),
}


@lru_cache(maxsize=256)
def skill_pattern(term: str) -> re.Pattern[str]:
    key = term.lower()
    phrases = _AMBIGUOUS_SKILLS.get(key, (term,))
    escaped = [re.escape(phrase).replace(r"\ ", r"\s+") for phrase in phrases]
    if key in {"r", "c", "go"}:
        # Preserve language spelling, without making the rest of the phrase case-sensitive.
        language = {"r": "R", "c": "C", "go": "Go"}[key]
        escaped = [re.sub(rf"\b{language}\b", rf"(?-i:{language})", phrase) for phrase in escaped]
    return re.compile(r"(?<![\w+#.])(?:" + "|".join(escaped) + r")(?![\w+#])", re.IGNORECASE)


@lru_cache(maxsize=256)
def _scoring_skill_pattern(skill: str, term: str) -> re.Pattern[str]:
    pattern = skill_pattern(term)
    # A specific named skill is not evidence for the broader category embedded in its name.
    if skill == "api" and term in {"api", "apis"}:
        return re.compile(r"(?<!\brest\s)(?<!\brestful\s)" + pattern.pattern, pattern.flags)
    if skill == "sql" and term == "sql":
        return re.compile(pattern.pattern + r"(?!\s+server\b)", pattern.flags)
    if skill == "security" and term == "security":
        return re.compile(r"(?<!\bcloud\s)(?<!\bapplication\s)(?<!\bnetwork\s)" + pattern.pattern, pattern.flags)
    return pattern


def _skill_patterns(skill: str, aliases: Mapping[str, str]) -> list[re.Pattern[str]]:
    return [_scoring_skill_pattern(skill, term) for term in (skill, *(a for a in aliases if aliases[a] == skill))]


_SECTION_HEADINGS = {
    # Use role summaries as fallback, but prefer explicit requirements when available.
    "intro": (
        "about the role", "about this role", "about the position", "about this position",
        "sobre a vaga", "sobre o cargo", "sobre el puesto", "acerca del puesto",
    ),
    "required": (
        "responsibilities & qualifications", "responsibilities and qualifications",
        "responsibilities & requirements", "responsibilities and requirements",
        "what you'll do & what you bring", "what you'll do and what you bring",
        "responsabilidades e qualificações", "responsabilidades e requisitos",
        "responsabilidades y cualificaciones", "responsabilidades y requisitos", "lo que buscamos",
        "requirements", "required", "required qualifications", "minimum qualifications", "basic qualifications",
        "must have", "must-haves", "what you bring", "what you'll need", "qualifications",
        "requisitos", "requisitos obrigatórios", "requisitos mínimos", "requisitos e qualificações", "qualificações",
        "requisitos y cualificaciones", "requisitos y calificaciones", "cualificaciones", "requisitos indispensables",
        "requisitos del puesto", "requisitos excluyentes", "requisitos necessários", "o que buscamos",
    ),
    "preferred": (
        "nice to have", "nice-to-have", "preferred", "preferred qualifications", "bonus points", "desirable",
        "diferenciais", "diferencial", "desejável", "desejáveis", "requisitos desejáveis", "qualificações desejáveis",
        "deseable", "requisitos deseables", "requisitos preferidos", "cualificaciones deseables",
        "calificaciones preferidas", "se valorará", "será um diferencial",
    ),
    "ignored": (
        "responsibilities", "key responsibilities", "job responsibilities", "duties",
        "what you'll do", "what you will do",
        "responsabilidades", "principais responsabilidades", "atribuições", "atividades",
        "responsabilidades e atribuições", "o que você vai fazer", "o que você fará", "qué harás", "lo que harás",
        "funciones", "responsabilidades principales", "responsabilidades del puesto",
        "about us", "about the company", "about the team", "who we are",
        "benefits", "perks", "what we offer", "compensation and benefits", "benefits and perks",
        "sobre nós", "sobre a empresa", "quem somos", "benefícios", "o que oferecemos",
        "sobre nosotros", "sobre la empresa", "quiénes somos", "beneficios", "qué ofrecemos", "lo que ofrecemos",
        "informações adicionais",
    ),
}


_HEADING_SECTIONS = {
    _normalized_text(heading): section for section, headings in _SECTION_HEADINGS.items() for heading in headings
}


_HEADING_LABELS = "|".join(re.escape(label) for label in sorted(_HEADING_SECTIONS, key=len, reverse=True))


_SECTION_HEADING = re.compile(
    rf"^(?:\d+[.)] +|[#*>•_–—\u2600-\u27bf\U0001f000-\U0001faff\ufe0f\u200d-] *)*"
    rf"(?P<label>{_HEADING_LABELS})(?:[*_]+)? *(?=$|:)"
)


_LEGACY_PREFERRED = re.compile(r"nice to have|preferred qualifications|bonus points|diferenciais", re.I)


def _job_skill_sections(title: str, description: str) -> tuple[str, str]:
    sections: dict[str, list[str]] = {key: [] for key in ("intro", "required", "preferred", "ignored")}
    active = "intro"
    found = set()
    for raw_line in description.splitlines():
        line = " ".join(raw_line.split())
        # Normalize only the label, so Unicode normalization cannot shift the content boundary.
        label, separator, content = line.partition(":")
        match = _SECTION_HEADING.fullmatch(_normalized_text(label).replace("’", "'"))
        if match:
            active = _HEADING_SECTIONS[match["label"]]
            found.add(active)
            if separator and content.strip():
                sections[active].append(content.strip())
        else:
            sections[active].append(line)
    if not found:
        text = f"{title}\n{description}"
        preferred = _LEGACY_PREFERRED.search(text)
        return (text[:preferred.start()], text[preferred.end():]) if preferred else (text, "")
    required = sections["required"] if "required" in found else [title, *sections["intro"]]
    return "\n".join(required), "\n".join(sections["preferred"])


_YEARS = r"\b(\d+)\+?\s*(?:years?|anos?|años?)\b"


_YEARS_GAP = r"[^.\n;•]{0,45}"


def _meets_experience(text: str, patterns: list[re.Pattern[str]], years: int | None) -> bool:
    if years is None:
        return False
    # Zero means the skill is known with no stated duration, not that it meets a positive cutoff.
    return not any(
        int(match.group(1)) > years
        for skill_pat in patterns
        for pattern in (_YEARS + _YEARS_GAP + skill_pat.pattern, skill_pat.pattern + _YEARS_GAP + _YEARS)
        for match in re.finditer(pattern, text, skill_pat.flags)
    )


def evaluate_job_fit(
    title: str,
    description: str | None,
    *,
    experience_years: Mapping[str, int],
    resume_text: str | None = None,
    lexical_scorer: LexicalScorer = compute_lexical_overlap,
) -> dict[str, float | list[str]]:
    req_b, pref_b = _job_skill_sections(title, description or "")
    aliases = skill_alias_index()
    experience = canonical_experience(experience_years, aliases)
    weights: dict[str, float] = {}
    for skill, weight in SKILL_WEIGHTS.items():
        key = canonical_skill(skill, aliases)
        weights[key] = max(weights.get(key, weight), weight)
    tot = earned = preferred_bonus = 0.0
    matched, missing = [], []
    for sk, bw in weights.items():
        patterns = _skill_patterns(sk, aliases)
        years = experience.get(sk)
        if any(pattern.search(req_b) for pattern in patterns):
            tot += bw
            if _meets_experience(req_b, patterns, years):
                earned += bw
                matched.append((sk, bw))
            else:
                missing.append(sk)
        elif any(pattern.search(pref_b) for pattern in patterns) and _meets_experience(pref_b, patterns, years):
            w = 0.3 * bw
            preferred_bonus += w
            matched.append((sk, w))
    base = earned / max(tot, 4.0) if tot > 0 else 0.35
    rs = min(1.0, base + preferred_bonus / max(tot, 4.0))
    ft = lexical_posting_text(title, description)
    tf = min(1.0, lexical_scorer("" if resume_text is None else resume_text, ft))
    fit = round(((0.70 * rs) + (0.30 * tf)) * 100, 1)
    matched.sort(key=lambda x: x[1], reverse=True)
    top_ats = list(dict.fromkeys(s.upper() if len(s) <= 4 else s.title() for s, _ in matched))[:5]
    return {
        "fit_percent": fit,
        "req_percent": round(rs * 100, 1),
        "tfidf_percent": round(tf * 100, 1),
        "top_ats": top_ats,
        "missing": list(dict.fromkeys(missing))[:5],
    }


def referral_count(company: str, *, referrals: Mapping[str, int]) -> int:
    """Count connections for a company name matched as a whole phrase."""
    name = _normalized_text(company)
    return sum(
        count for company_name, count in referrals.items()
        if _has_phrase(name, (candidate := _normalized_text(company_name))) or _has_phrase(candidate, name)
    ) if name else 0


def job_rank_key(fit_percent: float, company: str, *, referrals: Mapping[str, int]) -> tuple[float, int]:
    """Rank highest fit first, with referrals only breaking exact ties."""
    return fit_percent, referral_count(company, referrals=referrals)
