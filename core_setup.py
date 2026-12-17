import base64
import json
import os
import re
import shutil
# Subprocess is needed for isolated PDF parsing and a local, read-only Git query.
import subprocess  # nosec B404
import sys
from collections.abc import Iterable
from datetime import date
from typing import Literal, NotRequired, TypedDict
from urllib.parse import quote

import requests
from nacl import encoding, public

from i18n import PRIVACY_STRINGS, STRINGS

GITHUB_API = "https://api.github.com"
TEMPLATE_REPO = "alexandrepezzini/ai-job-radar-template"
_REPO_NAME = r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+?"
_GITHUB_REMOTE = re.compile(
    rf"(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)({_REPO_NAME})(?:\.git)?", re.IGNORECASE
)


# Atlassian PDF text can wrap a footer at spaces. Require the complete record so ordinary
# descriptions of an export or a past role are not removed.
_ATLASSIAN_EXPORT_FOOTER = re.compile(
    r"^[ \t]*Exported[ \t\n]{1,64}from[ \t\n]{1,64}[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
    r"[ \t\n]{1,64}by[ \t\n]{1,64}[\w:-]{1,128}[ \t\n]{1,64}on[ \t\n]{1,64}"
    r"\d{4}-\d{2}-\d{2}[T \t\n]\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?"
    r"(?:[ \t]?(?:Z|UTC|GMT|[+-]\d{2}:?\d{2}))?[ \t]*(?:\n|$)", re.IGNORECASE | re.MULTILINE | re.ASCII,
)
_ATLASSIAN_EXPORT_MARKER_LINE = re.compile(r"^[ \t]*exported_from_atlassian_cloud[ \t]*(?:\n|$)", re.I | re.M)
_ATLASSIAN_EXPORT_MARKER = re.compile(r"(?<!\w)exported_from_atlassian_cloud(?!\w)", re.I)


def sanitize_pii(text: str) -> str:
    """Best-effort local redaction for resume text, not an anonymization guarantee."""
    from unicodedata import category, normalize

    def without_marks(value: str) -> str:
        return "".join(ch for ch in normalize("NFKD", value) if not category(ch).startswith("M"))

    punctuation = str.maketrans("’‐‑–", "'---")
    candidate_marker = "[CANDIDATE_NAME_REMOVED]"
    normalized = normalize("NFKC", text or "").replace("\r\n", "\n").replace("\r", "\n")
    normalized = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\u061c]", "", normalized)
    normalized = _ATLASSIAN_EXPORT_MARKER.sub("", _ATLASSIAN_EXPORT_MARKER_LINE.sub("", normalized))
    lines = [line.strip() for line in _ATLASSIAN_EXPORT_FOOTER.sub("", normalized).splitlines()]
    headings = {
        "contact", "top skills", "languages", "certifications", "summary", "experience", "education",
        "contato", "principais competencias", "idiomas", "certificacoes", "resumo", "experiencia",
        "formacao academica", "contacto", "aptitudes principales", "certificaciones", "extracto", "educacion",
        "curriculum vitae", "resume", "professional profile", "sanitized professional profile",
        "sobre mi", "sobre mim", "about me",
    }
    non_name_words = set((
        "skills technical support project management data analytics analysis security cloud machine learning engineer "
        "engineering developer software administrator analyst consultant specialist manager architect professional "
        "senior junior staff principal lead systems solutions scrum agile sql server python java javascript linux "
        "kubernetes incident response active directory site reliability service services network product "
        "customer success amazon web microsoft azure google platform windows office "
        "quality assurance business intelligence "
        "english portuguese spanish ingles portugues espanol native fluent proficiency linkedin github gitlab "
        "suporte tecnico tecnica engenharia engenheiro engenheira analista sistemas dados seguranca gestao projetos "
        "desenvolvedor desenvolvedora soporte ingenieria ingeniero ingeniera desarrollador desarrolladora gestion "
        "proyectos especialista consultor consultora gerente servicio servicios"
    ).split())
    particles = {"da", "das", "de", "del", "di", "do", "dos", "du", "la", "las", "los", "van", "von"}
    non_names = non_name_words | particles
    letter_word = r"[^\W\d_]+(?:[-'][^\W\d_]+)*\.?"
    name = ""
    # A LinkedIn export can place multiple sidebar sections before the candidate's name.
    for line in lines[:100]:
        candidate_line = line.lstrip("# ").strip("* ")
        if candidate_line == candidate_marker:
            break
        candidate = without_marks(candidate_line).translate(punctuation)
        words = candidate.split()
        lower_words = [word.casefold() for word in words]
        if (
            not 2 <= len(words) <= 4
            or _is_work_heading(line)
            or " ".join(lower_words).rstrip(".") in headings
            or all(word.rstrip(".") in non_names for word in lower_words)
            or not all(re.fullmatch(letter_word, word) for word in words)
        ):
            continue
        capitalized = sum(
            word[0].isupper() and folded not in particles for word, folded in zip(words, lower_words, strict=True)
        )
        if capitalized >= 2 and all(word[0].isupper() or word in particles for word in words):
            name = " ".join(lower_words)
            break

    # Redact complete links and identifiers before generic phone/address matching can split them.
    label_sep = r"[^\S\n]*[.:#°-]?[^\S\n]*"
    birth_date = (
        r"(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|"
        r"\d{1,2}\s+(?:de\s+)?[^\W\d_]+\.?\s+(?:de\s+)?\d{4}|[^\W\d_]+\.?\s+\d{1,2},?\s+\d{4})"
    )
    rules = (
        (r"(?<![a-z0-9_.+%-])[a-z0-9_.+%-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+", "[EMAIL_REMOVED]"),
        (r"(?<![\w./@-])(?:https?://)?(?:www\.)?(?:linkedin\.com/in|github\.com|gitlab\.com)"
         r"/[\w%+-][^\s<>\[\](){}|,;\"']*", "[PROFILE_URL_REMOVED]"),
        (rf"(\b(?:date of birth|data de nascimento|fecha de nacimiento|nascimento|dob)\b{label_sep})"
         rf"{birth_date}\b", r"\1[DOB_REMOVED]"),
        (rf"(\bCPF\b{label_sep})\d{{11}}\b", r"\1[CPF_REMOVED]"),
        (r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b", "[CPF_REMOVED]"),
        (rf"(\bCNPJ\b{label_sep})\d{{14}}\b", r"\1[CNPJ_REMOVED]"),
        (r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b", "[CNPJ_REMOVED]"),
        (rf"(\bRG\b{label_sep})(?:[a-z]{{2}}[- ]?)?\d{{1,2}}\.?\d{{3}}\.?\d{{3}}[- ]?[\dx]\b",
         r"\1[RG_REMOVED]"),
        (r"\b[A-Z]{4}\d{6}[HM][A-Z]{5}[A-Z0-9]\d\b", "[CURP_REMOVED]"),
        (r"\b[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}\b", "[RFC_REMOVED]"),
        (rf"(\bCEP\b{label_sep})\d{{5}}-?\d{{3}}\b", r"\1[ZIP_REMOVED]"),
        (rf"(\bC\s*\.\s*P\.{label_sep})\d{{5}}\b", r"\1[ZIP_REMOVED]"),
    )
    email, profile, *other_rules = [(re.compile(pattern, re.I), replacement) for pattern, replacement in rules]
    street = (
        r"(?:Rua|Av\.|Avenida|Travessa|Street|St\.|Ave\.|Road|Rd\.|Blvd\.|Calle|Col\.|Colonia|N[uú]mero|Piso)"
    )
    address_field = re.compile(rf"\b{street}[ \t]+[^,;|\[\]\n]*?[^\s,;|\[\]](?=\s*(?:[,;|\[\]]|$))", re.I)
    address_label = re.compile(rf"\b(?:{street}\s|endere[cç]o\s*:|direcci[oó]n\s*:|address\s*:)", re.I)
    cep = re.compile(r"\b\d{5}-?\d{3}\b")
    phone = re.compile(
        r"(?<![\w+])(?:"
        r"(?:\+?\d{1,3}[ .-]?)?(?:\(\d{2,3}\)|\d{2,3})[ .-]?\d{4,5}[ .-]?\d{4}|"
        r"(?:\+?\d{1,3}[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]?\d{3}[ .-]?\d{4}"
        r")(?!\w|[.,]\d)"
    )
    currency = re.compile(r"(?:[$€£]|\b(?:USD|BRL|MXN|EUR|GBP)\b)[ \t]*$", re.I)

    def redact_link(match: re.Match[str]) -> str:
        link = match.group()
        return profile[1] + link[len(link.rstrip(".!?:")):]

    def redact_address(match: re.Match[str]) -> str:
        # Common technical phrases can contain tokens such as Road or Piso.
        field = match.group()
        if re.search(r"\b(?:road map|street address|piso salarial)\b", field, re.I) and not re.search(r"\d", field):
            return field
        return "[ADDRESS_REMOVED]"

    sanitized = []
    previous_line_is_address = False
    for line in lines:
        # Do this before email replacement: a profile URL can contain an email inside its query string.
        line = profile[0].sub(redact_link, line)
        line = email[0].sub(email[1], line)
        for pattern, replacement in other_rules:
            line = pattern.sub(replacement, line)
        # CEP is ambiguous with salary; require a nearby address cue in the same field,
        # or a standalone postal code directly after an address line.
        if previous_line_is_address and cep.fullmatch(line):
            line = "[ZIP_REMOVED]"
        else:
            line = cep.sub(
                lambda m: "[ZIP_REMOVED]"
                if address_label.search(re.split(r"[;|]", m.string[max(0, m.start() - 120):m.start()])[-1])
                and not currency.search(m.string[max(0, m.start() - 16):m.start()])
                else m.group(),
                line,
            )
        line = phone.sub(
            lambda m: m.group() if currency.search(m.string[max(0, m.start() - 16):m.start()]) else "[PHONE_REMOVED]",
            line,
        )
        line = address_field.sub(redact_address, line)
        previous_line_is_address = "[ADDRESS_REMOVED]" in line
        sanitized.append(line)
    joined = "\n".join(sanitized).strip()
    if not name:
        return joined

    # Map folded text offsets back to the original, including decomposed combining marks.
    folded_chars = []
    starts: list[int] = []
    ends: list[int] = []
    for index, char in enumerate(joined):
        folded_char = without_marks(char).casefold().translate(punctuation)
        if not folded_char and ends:
            ends[-1] = index + 1
        folded_chars.append(folded_char)
        starts.extend([index] * len(folded_char))
        ends.extend([index + 1] * len(folded_char))
    folded_text = "".join(folded_chars)
    words = name.split()
    parts = {part for part in re.split(r"[\s.'-]+", name) if len(part) >= 3}
    parts.update(word.rstrip(".") for word in words if len(word.rstrip(".")) >= 3)
    alternatives = [r"\s+".join(re.escape(word) for word in words)]
    alternatives.extend(re.escape(part) for part in sorted(parts, key=lambda part: (-len(part), part)))
    matches = re.compile(r"\[[a-z_]+_removed\]|(?<!\w)(?:" + "|".join(alternatives) + r")(?!\w)")
    chunks: list[str] = []
    cursor = 0
    for match in matches.finditer(folded_text):
        if match.group().startswith("["):
            continue
        start, end = starts[match.start()], ends[match.end() - 1]
        if start >= cursor:
            chunks.extend((joined[cursor:start], candidate_marker))
            cursor = end
    return "".join((*chunks, joined[cursor:]))


def sanitize_untrusted_text(text: str, max_chars: int = 8000) -> str:
    """Normalize and escape data embedded in a prompt, not model instructions."""
    from html import escape
    from unicodedata import normalize

    cleaned = normalize("NFKC", text or "")
    cleaned = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\u061c]", "", cleaned)
    # Heuristic markers help identify suspicious text; they are not a security boundary.
    inj_pats = [
        r"ignore\s+(?:all\s+)?(?:previous|above|prior)\s+instructions?",
        r"system\s+(?:prompt|override|command|instruction)",
        r"you\s+are\s+now\s+(?:a|an|in)\s+",
        r"disregard\s+(?:your\s+)?(?:rules|instructions)",
        r"(?:ignore|desconsidere)\s+(?:todas\s+)?as\s+instruções\s+anteriores",
        r"(?:ignora|ignore|olvida|olvide)\s+(?:todas\s+)?las\s+instrucciones\s+anteriores",
        r"<\s*/?\s*(?:system|assistant|user|prompt|instruction|untrusted_data)\s*>",
    ]
    for pattern in inj_pats:
        cleaned = re.sub(pattern, "[PROMPT_INJECTION_BLOCKED]", cleaned, flags=re.IGNORECASE)
    if max_chars <= 0:
        return ""
    escaped = escape(cleaned.strip()[:max_chars], quote=False)
    if len(escaped) <= max_chars:
        return escaped
    capped = escaped[:max_chars]
    # Do not leave a partial escape sequence at the truncation boundary.
    return re.sub(r"&[^;]*$", "", capped).rstrip()


MAX_UPLOAD_BYTES = 5 * 1024 * 1024
RESUME_PDF_MAX_PAGES = 15
GROWTH_PDF_MAX_PAGES = 40
PDF_MAX_TEXT_BYTES = 512 * 1024
PDF_TIMEOUT_SECONDS = 10

# Fixed worker code; the document goes through stdin, never into an argument or file.
_PDF_WORKER = """
import io
import sys
from collections.abc import Iterable

max_input, max_pages, max_text = map(int, sys.argv[1:])
try:
    if sys.platform.startswith('linux'):
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        cap = 512 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (min(soft, cap) if soft >= 0 else cap, hard))
    from pypdf import PdfReader, overwrite_configuration
    stream_cap = 16 * 1024 * 1024
    overwrite_configuration(
        array_based_stream_maximum_output_length=stream_cap,
        brotli_maximum_output_length=stream_cap,
        jbig2_maximum_output_length=stream_cap,
        lzw_maximum_output_length=stream_cap,
        run_length_maximum_output_length=stream_cap,
        zlib_maximum_output_length=stream_cap,
        stream_decoding_work_maximum_length=2 * stream_cap,
        jbig2dec_binary=None,
    )
    data = sys.stdin.buffer.read(max_input + 1)
    if len(data) > max_input:
        sys.exit(3)
    reader = PdfReader(io.BytesIO(data))
    if len(reader.pages) > max_pages:
        sys.exit(2)
    output = bytearray()
    for page in reader.pages:
        text = page.extract_text() or ''
        if len(text) > max_text - len(output):
            sys.exit(3)
        encoded = (text + '\\n').encode('utf-8', errors='replace')
        if len(encoded) > max_text - len(output):
            sys.exit(3)
        output.extend(encoded)
except Exception:
    sys.exit(1)
sys.stdout.buffer.write(output)
"""


_PAGINATION_WORD_RE = re.compile(
    r"^(?:[-–—|•·]\s*)?(?:page|p[aá]gina|p[aá]g\.?)\s*\d{1,3}(?:\s*(?:of|de|/)\s*\d{1,3})?(?:\s*[-–—|•·])?$",
    re.IGNORECASE,
)
_PAGINATION_RATIO_RE = re.compile(r"^(?:[-–—|•·]\s*)?(\d{1,3})\s*(?:of|de)\s*(\d{1,3})(?:\s*[-–—|•·])?$", re.IGNORECASE)
_PAGINATION_DASH_RE = re.compile(r"^[-–—]\s*\d{1,3}\s*[-–—]$")


def is_pagination_line(line: str) -> bool:
    """Return True only for standalone PDF/page-footer markers such as 'Page 1 of 5'."""
    trimmed = line.strip()
    if not trimmed or len(trimmed) > 40:
        return False
    if _PAGINATION_WORD_RE.fullmatch(trimmed) or _PAGINATION_DASH_RE.fullmatch(trimmed):
        return True
    match = _PAGINATION_RATIO_RE.fullmatch(trimmed)
    if match is None:
        return False
    current, total = int(match.group(1)), int(match.group(2))
    return 1 <= current <= total <= 99


def strip_pagination_lines(text: str) -> str:
    """Remove standalone PDF pagination markers while preserving all substantive lines."""
    if not text:
        return ""
    return "\n".join(line for line in text.splitlines() if not is_pagination_line(line))


def _extract_pdf(raw_bytes: bytes, *, max_pages: int) -> str:
    try:
        result = subprocess.run(  # noqa: S603  # nosec B603
            [sys.executable, "-I", "-B", "-c", _PDF_WORKER, str(MAX_UPLOAD_BYTES),
             str(max_pages), str(PDF_MAX_TEXT_BYTES)],
            input=raw_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=PDF_TIMEOUT_SECONDS,
            env={},
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise ValueError(f"PDF processing exceeded the {PDF_TIMEOUT_SECONDS}-second time limit.") from None
    except OSError:
        raise ValueError("Could not start PDF processing.") from None
    if result.returncode == 2:
        raise ValueError(f"PDF exceeds {max_pages}-page limit.")
    if result.returncode == 3 or len(result.stdout) > PDF_MAX_TEXT_BYTES:
        raise ValueError("PDF exceeds the extraction size limit.")
    if result.returncode != 0:
        raise ValueError("Could not read the PDF.")
    return strip_pagination_lines(result.stdout.decode("utf-8"))


RESUME_MAX_CHARS = 60_000


def validate_and_extract_upload(
    raw_bytes: bytes, filename: str, *, max_chars: int = 8000, growth: bool = False,
) -> str:
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError("File exceeds 5 MiB security limit.")
    safe_name = os.path.basename(filename or "").lower()
    if safe_name.endswith(".pdf"):
        if not raw_bytes.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF magic bytes.")
        max_pages = GROWTH_PDF_MAX_PAGES if growth else RESUME_PDF_MAX_PAGES
        raw = _extract_pdf(raw_bytes, max_pages=max_pages)
    elif safe_name.endswith((".md", ".txt")):
        raw = strip_pagination_lines(raw_bytes.decode("utf-8", errors="ignore"))
    else:
        raise ValueError("Unsupported file extension. Allowed: .pdf, .md, .txt")
    return sanitize_untrusted_text(sanitize_pii(raw), max_chars=max_chars)


def is_safe_public_host(hostname: str) -> bool:
    """Check a public DNS name without opening a connection."""
    from outbound_https import is_safe_public_host as check_public_host

    return check_public_host(hostname)


def get_github_repo() -> str:
    """Resolve an explicit setup destination or read the Git origin without credentials."""
    explicit = os.environ.get("AI_JOB_RADAR_SETUP_REPO")
    if explicit is not None:
        if (
            re.fullmatch(_REPO_NAME, explicit)
            and explicit.rsplit("/", 1)[-1] not in (".", "..")
            and explicit.lower() != TEMPLATE_REPO
        ):
            return explicit
        return ""
    try:
        git = shutil.which("git")
        if git is None or not os.path.isabs(git):
            return ""
        # Execute the resolved absolute path with fixed arguments and no shell.
        remote = (
            subprocess.check_output(  # noqa: S603  # nosec B603
                [git, "remote", "get-url", "origin"],
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
            .decode()
            .strip()
        )
        match = _GITHUB_REMOTE.fullmatch(remote)
        return match.group(1) if match else ""
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return ""


def _github_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}


def _private_github_repository(repo: str, token: str, session: requests.Session | None = None) -> dict | None:
    if (
        not re.fullmatch(_REPO_NAME, repo)
        or repo.rsplit("/", 1)[-1] in (".", "..")
        or repo.lower() == TEMPLATE_REPO
        or not token.strip()
    ):
        return None
    try:
        get = session.get if session is not None else requests.get
        response = get(
            f"{GITHUB_API}/repos/{repo}",
            headers=_github_headers(token),
            timeout=10,
            allow_redirects=False,
        )
        if response is None or response.status_code != 200:
            return None
        data = response.json()
        if (
            isinstance(data, dict)
            and data.get("private") is True
            and data.get("visibility", "private") == "private"
            and isinstance(data.get("full_name"), str)
            and data["full_name"].lower() == repo.lower()
        ):
            return data
    except (requests.RequestException, ValueError):
        pass
    return None


def _github_repo_is_private(repo: str, token: str, session: requests.Session | None = None) -> bool:
    return _private_github_repository(repo, token, session) is not None


def _default_branch(metadata: dict) -> str | None:
    """Accept only an unambiguous short Git branch name, never a fallback ref."""
    branch = metadata.get("default_branch")
    if not isinstance(branch, str) or not branch or branch == "HEAD" or branch.startswith(("-", "refs/")):
        return None
    if branch.endswith(".") or ".." in branch or "@{" in branch:
        return None
    if any(not char.isprintable() or char.isspace() or char in "~^:?*[\\" for char in branch):
        return None
    if any(not part or part.startswith(".") or part.endswith(".lock") for part in branch.split("/")):
        return None
    return branch if branch != "@" else None


def _privacy_message(key: str) -> None:
    locale = os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG", "")
    locale = locale.split(".", 1)[0].replace("_", "-")
    print(PRIVACY_STRINGS.get(locale, PRIVACY_STRINGS["en-US"])[key], file=sys.stderr)


def enforce_private_actions_guard() -> None:
    """Stop an Actions run before touching private data unless GitHub confirms a private copy."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    if not _github_repo_is_private(os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_TOKEN", "")):
        _privacy_message("privacy_guard_abort")
        raise SystemExit(2)


def _valid_provisioning_token(token: str) -> bool:
    # The prefix rejects classic tokens, but cannot prove scope or expiry.
    return re.fullmatch(r"github_pat_[A-Za-z0-9_]+", token) is not None


def _provisioning_session() -> requests.Session:
    session = requests.Session()
    # Do not let .netrc or ambient proxy settings supply credentials.
    session.trust_env = False
    return session


def verify_private_repo_guard(token: str | None = None) -> bool:
    """Verify a private origin using only the explicitly supplied fine-grained token."""
    if token is not None and _valid_provisioning_token(token):
        with _provisioning_session() as session:
            if _github_repo_is_private(get_github_repo(), token, session):
                return True
    _privacy_message("privacy_guard_setup")
    return False


def _publication_branch(metadata: dict) -> str | None:
    branch = _default_branch(metadata)
    return branch if branch is not None and len(branch.encode("utf-8")) <= 1024 else None


def get_private_publication_target(token: str) -> tuple[str, str] | None:
    """Return the verified private origin and default branch for explicit confirmation."""
    if not _valid_provisioning_token(token):
        return None
    with _provisioning_session() as session:
        repo = get_github_repo()
        metadata = _private_github_repository(repo, token, session)
        branch = _publication_branch(metadata) if metadata is not None else None
        return (repo, branch) if branch is not None else None


SCHEDULE_CRONS = {
    "1x": "17 12 * * *",
    "2x": "17 12,22 * * *",
    "4x": "17 0,6,12,18 * * *",
    "12x": "17 */2 * * *",
    "weekly": "17 12 * * 1",
}
WIZARD_UTC_OFFSETS = (-8, -6, -5, -4, -3, 0, 1, 2, 5.5, 9)
WIZARD_DEFAULT_OFFSETS = {"en-US": -5, "pt-BR": -3, "es-MX": -6}


def parse_utc_offset(value: str | int | float) -> float:
    """Accept fixed UTC offset hours, with optional HH:MM notation."""
    text = str(value).strip().upper().removeprefix("UTC")
    match = re.fullmatch(r"([+-]?)([0-9]{1,2}):([0-5][0-9])", text)
    if match:
        sign, hours, minutes = match.groups()
        offset = (-1 if sign == "-" else 1) * (int(hours) + int(minutes) / 60)
    else:
        offset = float(text)
    if not -12 <= offset <= 14:
        raise ValueError("Invalid UTC offset")
    return round(offset * 60) / 60


def _clock(minutes: int) -> str:
    hour, minute = divmod(minutes % 1440, 60)
    return f"{hour:02}:{minute:02}"


def utc_offset_label(offset: float) -> str:
    minutes = round(abs(offset) * 60)
    hours, remainder = divmod(minutes, 60)
    suffix = f":{remainder:02}" if remainder else ""
    return f"UTC{'-' if offset < 0 else '+'}{hours}{suffix}"


def schedule_times(freq: str, offset: float, locale: str) -> tuple[str, str]:
    """Return UTC and local time labels for a wizard cron expression."""
    minute, hours, _, _, weekday = SCHEDULE_CRONS[freq].split()
    clock_hours = range(0, 24, int(hours[2:])) if hours.startswith("*/") else [int(h) for h in hours.split(",")]
    utc_minutes = [hour * 60 + int(minute) for hour in clock_hours]
    local_minutes = [m + round(offset * 60) for m in utc_minutes]
    utc_text = ", ".join(map(_clock, utc_minutes))
    local_text = ", ".join(map(_clock, local_minutes))
    if weekday == "1":
        strings = STRINGS.get(locale, STRINGS["en-US"])
        utc_text = strings["chat_monday"].format(times=utc_text)
        day = "tuesday" if local_minutes[0] >= 1440 else "monday"
        local_text = strings[f"chat_{day}"].format(times=local_text)
    return utc_text, local_text


def schedule_label(freq: str, offset: float, locale: str) -> str:
    # The wizard copy also imports CLI setup; keep this import out of module initialization.
    from wizard_i18n import SCHEDULE_FREQUENCY_NAMES

    strings = STRINGS.get(locale, STRINGS["en-US"])
    utc_times, local_times = schedule_times(freq, offset, locale)
    shared_key = {"1x": "f1", "2x": "f2", "weekly": "fw"}.get(freq)
    names = SCHEDULE_FREQUENCY_NAMES.get(locale, SCHEDULE_FREQUENCY_NAMES["en-US"])
    name = strings[shared_key] if shared_key is not None else names[freq]
    return strings["schedule_label"].format(
        name=name, utc=utc_times, local=local_times, offset=utc_offset_label(offset),
    )


def update_schedule_cron(freq: str):
    cron_expr = SCHEDULE_CRONS.get(freq, SCHEDULE_CRONS["1x"])
    wf_path = ".github/workflows/job_monitor.yml"
    if os.path.exists(wf_path):
        with open(wf_path, encoding="utf-8") as f:
            txt = f.read()
        txt = re.sub(r"- cron: '[^']+'", f"- cron: '{cron_expr}'", txt, count=1)
        with open(wf_path, "w", encoding="utf-8") as f:
            f.write(txt)


def toggle_audit_schedule(has_gemini: bool) -> None:
    wf_path = ".github/workflows/weekly_audit.yml"
    if os.path.exists(wf_path):
        with open(wf_path, encoding="utf-8") as f:
            txt = f.read()
        schedule = "schedule:\n    - cron: '30 11 * * 0'"
        disabled = "# schedule:\n  #   - cron: '30 11 * * 0'"
        # Normalize schedules saved by earlier versions of setup.
        txt = txt.replace("0 13 * * 0", "30 11 * * 0")
        txt = txt.replace(disabled, schedule) if has_gemini else txt.replace(schedule, disabled)
        with open(wf_path, "w", encoding="utf-8") as f:
            f.write(txt)


class SecretsResult(TypedDict):
    secrets_saved: bool
    failed_secrets: dict[str, str]
    triggered: list[str]
    failed_workflows: list[str]
    publication_status: NotRequired[Literal["published", "failed"]]


_PROFILE_PUBLICATION_MAX_BYTES = 256 * 1024  # Per file, before JSON request encoding.


def _check_saved_resume_size(size: int) -> None:
    if size > _PROFILE_PUBLICATION_MAX_BYTES:
        raise ValueError(f"Saved résumé exceeds the {_PROFILE_PUBLICATION_MAX_BYTES // 1024} KiB limit.")


def read_saved_resume(path: str) -> str:
    """Read a complete UTF-8 résumé within the publication byte limit; never return a prefix."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(_PROFILE_PUBLICATION_MAX_BYTES + 1)
    except FileNotFoundError:
        return ""
    except OSError:
        raise ValueError("Could not read the saved résumé.") from None
    _check_saved_resume_size(len(data))
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        raise ValueError("Saved résumé must be valid UTF-8 text.") from None
    if "\0" in text:
        raise ValueError("Saved résumé must not contain NUL characters.")
    return text


def validate_saved_resume(text: str) -> None:
    """Check the exact résumé payload before replacing the local file."""
    _check_saved_resume_size(len(text))  # Avoid encoding already oversized text.
    if "\0" in text:
        raise ValueError("Saved résumé must not contain NUL characters.")
    try:
        _check_saved_resume_size(len(text.encode("utf-8")))
    except UnicodeError:
        raise ValueError("Saved résumé must be valid UTF-8 text.") from None


_GIT_SHA = re.compile(r"[0-9a-f]{40}")


def _reject_non_json_constant(value: str) -> None:
    raise ValueError("Invalid JSON constant")


def _valid_publication_content(profile_json: str, resume_text: str) -> bool:
    try:
        for content in (profile_json, resume_text):
            if (
                not isinstance(content, str)
                or len(content) > _PROFILE_PUBLICATION_MAX_BYTES
                or not content.strip()
                or "\0" in content
                or len(content.encode("utf-8")) > _PROFILE_PUBLICATION_MAX_BYTES
            ):
                return False
        return isinstance(json.loads(profile_json, parse_constant=_reject_non_json_constant), dict)
    except (ValueError, RecursionError):
        return False


def _git_sha(data: object) -> str | None:
    sha = data.get("sha") if isinstance(data, dict) else None
    return sha if isinstance(sha, str) and _GIT_SHA.fullmatch(sha) else None


class _PublicationRequestOptions(TypedDict):
    headers: dict[str, str]
    timeout: int
    allow_redirects: bool


def _publish_private_profile(
    session: requests.Session, repo: str, token: str, branch: str, profile_json: str, resume_text: str,
) -> bool:
    """Publish both files in one commit on a previously verified default branch."""
    base = f"{GITHUB_API}/repos/{repo}/git"
    branch_path = quote(branch, safe="/")
    ref_url = f"{base}/ref/heads/{branch_path}"
    options: _PublicationRequestOptions = {
        "headers": _github_headers(token), "timeout": 10, "allow_redirects": False,
    }

    def read_head() -> str | None:
        response = session.get(ref_url, **options)
        if response.status_code != 200:
            return None
        data = response.json()
        if not isinstance(data, dict) or data.get("ref") != f"refs/heads/{branch}":
            return None
        target = data.get("object")
        return _git_sha(target) if isinstance(target, dict) and target.get("type") == "commit" else None

    try:
        head = read_head()
        if head is None:
            return False
        response = session.get(f"{base}/commits/{head}", **options)
        if response.status_code != 200:
            return False
        data = response.json()
        if _git_sha(data) != head:
            return False
        base_tree = _git_sha(data.get("tree"))
        if base_tree is None:
            return False

        # GitHub creates the two blobs from inline content. Leaving other paths
        # out of this tree update preserves them in the base tree.
        entries = [
            {"path": path, "mode": "100644", "type": "blob", "content": content}
            for path, content in (("user_profile.json", profile_json), ("sanitized_resume.md", resume_text))
        ]
        response = session.post(f"{base}/trees", json={"base_tree": base_tree, "tree": entries}, **options)
        tree = _git_sha(response.json()) if response.status_code == 201 else None
        if tree is None:
            return False
        response = session.post(
            f"{base}/commits",
            json={"message": "Publish Job Radar profile", "tree": tree, "parents": [head]},
            **options,
        )
        commit = _git_sha(response.json()) if response.status_code == 201 else None
        if commit is None:
            return False
        response = session.patch(f"{base}/refs/heads/{branch_path}", json={"sha": commit, "force": False}, **options)
        return response.status_code == 200 and read_head() == commit
    except (requests.RequestException, ValueError, RecursionError):
        # Never log or surface request data, response bodies, or server error strings.
        return False


_PROVISIONABLE_SECRETS = frozenset({
    "GMAIL_USER", "GMAIL_APP_PASSWORD", "TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID", "GEMINI_API_KEY",
})
_DISPATCHABLE_WORKFLOWS = frozenset({"job_monitor.yml", "weekly_audit.yml"})


def _dispatch_github_workflow(
    session: requests.Session, repo: str, token: str, workflow: str, branch: str,
) -> bool:
    if workflow not in _DISPATCHABLE_WORKFLOWS:
        return False
    try:
        return session.post(
            f"{GITHUB_API}/repos/{repo}/actions/workflows/{workflow}/dispatches",
            json={"ref": branch},
            headers=_github_headers(token),
            timeout=10,
            allow_redirects=False,
        ).status_code in (200, 204)
    except requests.RequestException:
        return False


def dispatch_private_github_workflow(repo: str, token: str, workflow: str) -> bool:
    """Dispatch an existing workflow only to a freshly verified default branch."""
    if workflow not in _DISPATCHABLE_WORKFLOWS:
        return False
    with _provisioning_session() as session:
        metadata = _private_github_repository(repo, token, session)
        branch = _default_branch(metadata) if metadata is not None else None
        return branch is not None and _dispatch_github_workflow(session, repo, token, workflow, branch)


def push_secrets_and_trigger(
    secrets_dict: dict[str, str],
    trigger_wfs: list[str] | None = None,
    *,
    token: str = "",
    publication: tuple[str, str, str, str] | None = None,
) -> SecretsResult:
    """Save secrets, then publish the confirmed profile if requested, then dispatch."""
    res: SecretsResult = {"secrets_saved": False, "failed_secrets": {}, "triggered": [], "failed_workflows": []}
    if publication is not None:
        res["publication_status"] = "failed"
        res["failed_workflows"] = list(trigger_wfs or [])
    if not secrets_dict:
        return res
    if not _valid_provisioning_token(token):
        res["failed_secrets"].update(dict.fromkeys(secrets_dict, "repository_not_verified"))
        return res
    with _provisioning_session() as session:
        return _provision(session, get_github_repo(), token, secrets_dict, trigger_wfs or [], res, publication)


def _provision(
    session: requests.Session,
    repo: str,
    token: str,
    secrets_dict: dict[str, str],
    trigger_wfs: list[str],
    res: SecretsResult,
    publication: tuple[str, str, str, str] | None,
) -> SecretsResult:
    failures = res["failed_secrets"]
    metadata = _private_github_repository(repo, token, session)
    if metadata is None:
        failures.update(dict.fromkeys(secrets_dict, "repository_not_verified"))
        return res
    branch = _publication_branch(metadata) if publication is not None else _default_branch(metadata)
    if publication is not None:
        confirmed_repo, confirmed_branch, profile_json, resume_text = publication
        if branch is None or branch != confirmed_branch or repo.lower() != confirmed_repo.lower():
            failures.update(dict.fromkeys(secrets_dict, "repository_not_verified"))
            return res
        if not _valid_publication_content(profile_json, resume_text):
            failures.update(dict.fromkeys(secrets_dict, "invalid_publication"))
            return res
    base = f"{GITHUB_API}/repos/{repo}/actions"
    headers = _github_headers(token)
    try:
        response = session.get(f"{base}/secrets/public-key", headers=headers, timeout=10, allow_redirects=False)
        if response.status_code != 200:
            failures.update(dict.fromkeys(secrets_dict, f"public_key_http_{response.status_code}"))
            return res
        payload = response.json()
        key_id = payload["key_id"]
        if not isinstance(key_id, str) or not key_id:
            raise ValueError("Invalid key ID")
        box = public.SealedBox(public.PublicKey(payload["key"].encode(), encoding.Base64Encoder))
    except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError):
        failures.update(dict.fromkeys(secrets_dict, "public_key_unavailable"))
        return res
    for name, value in secrets_dict.items():
        if name not in _PROVISIONABLE_SECRETS or not value.strip():
            failures[name] = "invalid_secret"
            continue
        try:
            encrypted = base64.b64encode(box.encrypt(value.encode())).decode()
            response = session.put(
                f"{base}/secrets/{name}",
                json={"encrypted_value": encrypted, "key_id": key_id},
                headers=headers,
                timeout=10,
                allow_redirects=False,
            )
            if response.status_code not in (201, 204):
                failures[name] = f"http_{response.status_code}"
        except (requests.RequestException, ValueError, RuntimeError):
            failures[name] = "write_failed"
    if failures:
        return res
    res["secrets_saved"] = True
    if publication is not None:
        _, _, profile_json, resume_text = publication
        if branch is None or not _publish_private_profile(session, repo, token, branch, profile_json, resume_text):
            return res
        res["publication_status"] = "published"
        res["failed_workflows"].clear()
    for workflow in trigger_wfs:
        if branch is not None and _dispatch_github_workflow(session, repo, token, workflow, branch):
            res["triggered"].append(workflow)
        else:
            res["failed_workflows"].append(workflow)
    return res


def extract_recent_roles(clean_text: str) -> list[str]:
    normalized = re.sub(r"[|•·–—/]+", "\n", clean_text)
    role_pat = re.compile(
        r"\b((?:Senior|Staff|Principal|Lead|Junior|Mid|Enterprise|Cloud|Technical|Application|Product|Security|"
        r"Software|Backend|Frontend|Full[- ]?Stack|DevOps|SRE|Data|QA|Solutions|"
        r"Customer|Incident|Systems|Network|IT)?\s*"
        r"(?:Support|Security|Software|Systems|Network|Cloud|Data|DevOps|Platform|Solutions|Escalation|Reliability|QA|Test|Integration|Implementation)?\s*"
        r"(?:Engineer|Developer|Analyst|Architect|Specialist|Manager|Administrator|Consultant|Lead|Technician|Engenheiro|Analista|Desenvolvedor|Especialista))\b",
        re.I,
    )
    found: list[str] = []
    for line in normalized.splitlines():
        line_c = line.strip()
        if 4 <= len(line_c) <= 85:
            m = role_pat.search(line_c)
            if m:
                title = re.sub(r"\s+", " ", m.group(1)).strip().title()
                if title.lower() not in {x.lower() for x in found}:
                    found.append(title)
        if len(found) == 3:
            break
    return found


_SKILL_CATALOG = (
    "python", "java", "typescript", "javascript", "react", "node", "golang", "rust", "c#", "c++",
    "sql", "oracle", "sql server", "postgresql", "mysql", "mongodb", "aws", "azure", "gcp",
    "kubernetes", "docker", "terraform", "linux", "splunk", "datadog", "grafana", "prometheus",
    "api", "rest api", "webhook", "jira", "confluence", "atlassian", "incident response", "rca", "root cause",
    "troubleshooting", "support", "escalation", "security", "cloud security", "siem", "iam", "soar", "git",
    "ci/cd", "har", "devtools", "root cause analysis", "sla", "slo", "runbook", "post-mortem", "war room",
    "cyber security", "devsecops", "cloud", "logs", "dns", "ssl", "networking", "observability",
)
_SKILL_PATTERNS = {s: re.compile(rf"(?<![\w+#]){re.escape(s)}(?![\w+#])", re.I) for s in _SKILL_CATALOG}
_EXPERIENCE_SEGMENTS = re.compile(r"[\r\n•●▪◦·]+|(?<=[.!?])\s+")
_EXPERIENCE_YEARS = re.compile(r"(?<![\w.,])([0-9]{1,2})\+?\s*(?:years?|anos?|años?)\b", re.I)


_MONTHS = {
    name: month
    for month, names in enumerate((
        "jan january janeiro ene enero", "feb february fev fevereiro febrero",
        "mar march março marco marzo", "apr april abr abril", "may mai maio mayo",
        "jun june junho junio", "jul july julho julio", "aug august ago agosto",
        "sep sept september set setembro septiembre setiembre", "oct october out outubro octubre",
        "nov november novembro noviembre", "dec december dez dezembro dic diciembre",
    ), 1)
    for name in names.split()
}
_YEAR = r"(?:19|20)\d{2}"
_MONTH_NAME = "(?:" + "|".join(_MONTHS) + ")"
_JOB_DATE = rf"(?:{_MONTH_NAME}\.?\s+(?:de\s+)?{_YEAR}|(?:0?[1-9]|1[0-2])/{_YEAR}|{_YEAR})"
_JOB_PERIOD = re.compile(
    rf"(?<!\w)(?P<start>{_JOB_DATE})\s*(?:[-–—]|\b(?:to|a|até|hasta)\b)\s*"
    rf"(?P<end>{_JOB_DATE}|present|current|now|atual(?:mente)?|presente|(?:la\s+)?actualidad|hoje|today)(?!\w)", re.I,
)
_WORK_HEADING = re.compile(
    r"(?:work experience|professional experience|experience|employment history|career history|"
    r"experi[eê]ncia(?:s)?(?: profissiona(?:l|is))?|hist[oó]rico profissional|"
    r"experiencia(?: laboral| profesional)?|historial laboral)", re.I,
)
_OTHER_HEADING = re.compile(
    r"(?:education|educa[cç][aã]o|educaci[oó]n|forma[cç][aã]o(?: acad[eê]mica)?|formaci[oó]n(?: acad[eé]mica)?|"
    r"(?:technical |core )?skills|(?:habilidades|compet[eê]ncias)(?: t[eé]cnicas)?|competencias|"
    r"certifications|certifica[cç][oõ]es|certificaciones|projects|projetos|proyectos|"
    r"growth(?: &amp; achievements| & achievements)?|summary|resumo|resumen|languages|idiomas|interests)", re.I,
)
_ROLE_HEADER = re.compile(
    r"\b(?:engineer|analyst|manager|developer|specialist|consultant|architect|"
    r"engenheir[oa]|analista|gerente|desenvolvedor[a]?|especialista|consultor[a]?|"
    r"ingenier[oa]|desarrollador[a]?)\b", re.I,
)


def _is_work_heading(line: str) -> bool:
    return _WORK_HEADING.fullmatch(line.strip("#* :")) is not None


def _job_month(value: str) -> tuple[int, bool]:
    year = int(value[-4:])
    prefix = value[:-4].strip().lower().removesuffix(" de").strip().rstrip("./")
    month = int(prefix) if prefix.isdecimal() else _MONTHS.get(prefix, 1)
    return year * 12 + month - 1, bool(prefix)


def _employment_skill_months(text: str, today: date) -> dict[str, int]:
    periods: dict[str, list[tuple[int, int]]] = {}
    current: tuple[int, int] | None = None
    in_work_section = False
    allow_inline_roles = True
    now = today.year * 12 + today.month - 1
    for raw in text.splitlines():
        line = raw.strip()
        heading = line.strip("#* :")
        if _is_work_heading(line):
            current, in_work_section, allow_inline_roles = None, True, True
            continue
        if _OTHER_HEADING.fullmatch(heading.split(":", 1)[0].strip()):
            current, in_work_section, allow_inline_roles = None, False, False
            continue
        bullet = re.match(r"(?:[-*•●▪◦·]\s+|\d+[.)]\s+)", line)
        period = _JOB_PERIOD.search(heading) if not bullet else None
        if period:
            current = None
            prefix = heading[:period.start()].strip(" ,|:-–—(")
            suffix = heading[period.end():].strip(" ,|:-–—)")
            if suffix or not (in_work_section or (allow_inline_roles and _ROLE_HEADER.search(prefix))):
                continue
            start, precise_start = _job_month(period["start"])
            end_text = period["end"]
            if end_text[-1].isdigit():
                end, _ = _job_month(end_text)
            else:
                end = now if precise_start else today.year * 12
            if start < end <= now:
                current = (start, end)
            continue
        if not line:
            continue
        if line.startswith("#") or (
            not bullet and not line.endswith((".", "!", "?")) and len(line.split()) <= 8
            and _ROLE_HEADER.search(line)
        ):
            current = None
        if current is not None:
            for skill, pattern in _SKILL_PATTERNS.items():
                if pattern.search(line):
                    periods.setdefault(skill, []).append(current)

    totals = {}
    for skill, ranges in periods.items():
        total, previous_end = 0, 0
        for start, end in sorted(ranges):
            total += max(0, end - max(start, previous_end))
            previous_end = max(previous_end, end)
        totals[skill] = total
    return totals


# Keep in sync with docs/profile-suggestions.mjs.
_ADJACENT_ROLES = (
    ("aws|cloud|docker|kubernetes|ci/cd|observability", r"devops|platform engineer|site reliability|cloud engineer",
     ("DevOps Engineer", "Site Reliability Engineer", "Platform Engineer")),
    ("support|jira|escalation|atlassian|ticketing", r"support|service desk|suporte|soporte",
     ("Technical Support Engineer", "IT Support Specialist", "Application Support Analyst")),
    ("security|siem|forensics|incident response", r"security|segurança|seguridad|\bsoc\b",
     ("Security Analyst", "SOC Analyst", "Incident Response Analyst")),
    ("api|rest api|java|node|python|react", r"developer|software|desenvolvedor|desarrollador",
     ("Software Engineer", "Backend Developer", "Full Stack Developer")),
    ("sql|oracle|analytics", r"data analyst|business intelligence|analista de dados|analista de datos",
     ("Data Analyst", "Business Intelligence Analyst", "Reporting Analyst")),
)


def suggest_adjacent_titles(skills: Iterable[str], titles: Iterable[str]) -> list[str]:
    """Suggest search titles from skill evidence and current targets, without inferring experience."""
    from config import canonical_skill, skill_alias_index

    aliases = skill_alias_index()
    known = {canonical_skill(skill, aliases) for skill in skills}
    selected = {" ".join(title.lower().split()) for title in titles}
    current = ", ".join(sorted(selected))
    return [
        title for keys, pattern, group in _ADJACENT_ROLES
        if known.intersection(keys.split("|")) or re.search(pattern, current)
        for title in group if title.lower() not in selected
    ][:6]


def infer_experience_and_skills(clean_text: str, *, today: date | None = None) -> dict[str, int]:
    """Use explicit skill durations or infer whole years from dated employment blocks."""
    found: dict[str, int] = {}
    for segment in _EXPERIENCE_SEGMENTS.split(clean_text):
        years = max((int(n) for n in _EXPERIENCE_YEARS.findall(segment) if 1 <= int(n) <= 35), default=0)
        for skill, pattern in _SKILL_PATTERNS.items():
            if pattern.search(segment):
                found[skill] = max(years, found.get(skill, 0))
    for skill, months in _employment_skill_months(clean_text, today or date.today()).items():
        if not found.get(skill):
            found[skill] = min(months // 12, 35)
    return found


def parse_linkedin_connections_csv(raw_bytes: bytes, filename: str) -> dict[str, int]:
    import csv

    if len(raw_bytes) > 10 * 1024 * 1024:
        raise ValueError("Connections file exceeds 10 MiB limit.")
    if not (filename or "").lower().endswith(".csv"):
        raise ValueError("LinkedIn Connections file must be a .csv file.")
    text = raw_bytes.decode("utf-8", errors="ignore")
    lines = text.splitlines()
    start_idx = 0
    for i, line in enumerate(lines[:10]):
        if "First Name" in line and "Company" in line:
            start_idx = i
            break
    reader = csv.DictReader(lines[start_idx:])
    company_counts: dict[str, int] = {}
    for row in reader:
        comp = sanitize_untrusted_text((row.get("Company") or "").strip(), max_chars=80)
        if comp and len(comp) >= 2:
            company_counts[comp] = company_counts.get(comp, 0) + 1
    return dict(sorted(company_counts.items(), key=lambda x: x[1], reverse=True)[:150])
