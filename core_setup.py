import os
import re
import base64
import subprocess
import sys
from typing import TypedDict
import requests
from nacl import encoding, public

from i18n import PRIVACY_STRINGS

GITHUB_API = "https://api.github.com"
TEMPLATE_REPO = "alexandrepezzini/ai-job-radar-template"
_REPO_NAME = r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+?"
_GITHUB_REMOTE = re.compile(
    rf"(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)({_REPO_NAME})(?:\.git)?", re.IGNORECASE
)


def sanitize_pii(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines()]
    for idx, line in enumerate(lines[:5]):
        if line and not line.startswith("#") and 2 <= len(line.split()) <= 5 and re.match(r"^[A-Za-zÀ-ÿ\s.-]+$", line):
            lines[idx] = "[CANDIDATE_NAME_REMOVED]"
            break
    joined = "\n".join(lines)
    joined = re.sub(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", "[EMAIL_REMOVED]", joined)
    joined = re.sub(r"\+?\d{1,3}[\s.-]?\(?\d{2,3}\)?[\s.-]?\d{4,5}[\s.-]?\d{4}", "[PHONE_REMOVED]", joined)
    joined = re.sub(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b", "[CPF_REMOVED]", joined)
    joined = re.sub(r"\b\d{5}-\d{3}\b", "[ZIP_REMOVED]", joined)
    joined = re.sub(
        r"\b(?:Rua|Av\.|Avenida|Travessa|Street|St\.|Ave\.|Road|Rd\.|Blvd\.)\s+[^\n,]{3,60}",
        "[ADDRESS_REMOVED]",
        joined,
        flags=re.I,
    )
    joined = re.sub(
        r"https?://(?:www\.)?(?:linkedin\.com/in|github\.com)/[a-zA-Z0-9_-]+/?",
        "[PROFILE_URL_REMOVED]",
        joined,
        flags=re.I,
    )
    return joined.strip()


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
PDF_MAX_PAGES = 15
PDF_MAX_TEXT_BYTES = 512 * 1024
PDF_TIMEOUT_SECONDS = 10

# Fixed worker code; the document goes through stdin, never into an argument or file.
_PDF_WORKER = """
import io
import sys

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


def _extract_pdf(raw_bytes: bytes) -> str:
    try:
        result = subprocess.run(  # noqa: S603  # nosec B603
            [sys.executable, "-I", "-B", "-c", _PDF_WORKER, str(MAX_UPLOAD_BYTES),
             str(PDF_MAX_PAGES), str(PDF_MAX_TEXT_BYTES)],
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
        raise ValueError(f"PDF exceeds {PDF_MAX_PAGES}-page limit.")
    if result.returncode == 3 or len(result.stdout) > PDF_MAX_TEXT_BYTES:
        raise ValueError("PDF exceeds the extraction size limit.")
    if result.returncode != 0:
        raise ValueError("Could not read the PDF.")
    return result.stdout.decode("utf-8")


def validate_and_extract_upload(raw_bytes: bytes, filename: str) -> str:
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError("File exceeds 5 MiB security limit.")
    safe_name = os.path.basename(filename or "").lower()
    if safe_name.endswith(".pdf"):
        if not raw_bytes.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF magic bytes.")
        raw = _extract_pdf(raw_bytes)
    elif safe_name.endswith((".md", ".txt")):
        raw = raw_bytes.decode("utf-8", errors="ignore")
    else:
        raise ValueError("Unsupported file extension. Allowed: .pdf, .md, .txt")
    return sanitize_untrusted_text(sanitize_pii(raw))


def is_safe_public_host(hostname: str) -> bool:
    """Check a public DNS name without opening a connection."""
    from outbound_https import is_safe_public_host as check_public_host

    return check_public_host(hostname)


def get_github_repo() -> str:
    """Read only the origin URL; never invoke a credential helper."""
    try:
        remote = (
            subprocess.check_output(
                ["git", "remote", "get-url", "origin"],  # noqa: S607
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


def _github_repo_is_private(repo: str, token: str, session: requests.Session | None = None) -> bool:
    if (
        not re.fullmatch(_REPO_NAME, repo)
        or repo.rsplit("/", 1)[-1] in (".", "..")
        or repo.lower() == TEMPLATE_REPO
        or not token.strip()
    ):
        return False
    try:
        get = session.get if session is not None else requests.get
        response = get(
            f"{GITHUB_API}/repos/{repo}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            timeout=10,
            allow_redirects=False,
        )
        if response is None or response.status_code != 200:
            return False
        data = response.json()
        return isinstance(data, dict) and data.get("private") is True and data.get("visibility", "private") == "private"
    except (requests.RequestException, ValueError):
        return False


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


def verify_private_repo_guard(token: str = "") -> bool:
    """Verify a private origin using only the explicitly supplied fine-grained token."""
    if _valid_provisioning_token(token):
        with _provisioning_session() as session:
            if _github_repo_is_private(get_github_repo(), token, session):
                return True
    _privacy_message("privacy_guard_setup")
    return False


def update_schedule_cron(freq: str):
    cron_map = {"1x": "17 12 * * *", "2x": "17 12,22 * * *", "weekly": "17 12 * * 1"}
    cron_expr = cron_map.get(freq, "17 12 * * *")
    wf_path = ".github/workflows/job_monitor.yml"
    if os.path.exists(wf_path):
        with open(wf_path, encoding="utf-8") as f:
            txt = f.read()
        txt = re.sub(r"- cron: '[^']+'", f"- cron: '{cron_expr}'", txt, count=1)
        with open(wf_path, "w", encoding="utf-8") as f:
            f.write(txt)


def toggle_audit_schedule(has_gemini: bool):
    wf_path = ".github/workflows/weekly_audit.yml"
    if os.path.exists(wf_path):
        with open(wf_path, encoding="utf-8") as f:
            txt = f.read()
        if has_gemini:
            txt = txt.replace("# schedule:\n  #   - cron: '0 13 * * 0'", "schedule:\n    - cron: '0 13 * * 0'")
        else:
            txt = txt.replace("schedule:\n    - cron: '0 13 * * 0'", "# schedule:\n  #   - cron: '0 13 * * 0'")
        with open(wf_path, "w", encoding="utf-8") as f:
            f.write(txt)


class SecretsResult(TypedDict):
    secrets_saved: bool
    failed_secrets: dict[str, str]
    triggered: list[str]
    failed_workflows: list[str]


_PROVISIONABLE_SECRETS = frozenset({
    "GMAIL_USER", "GMAIL_APP_PASSWORD", "TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID", "GEMINI_API_KEY",
})
_DISPATCHABLE_WORKFLOWS = frozenset({"job_monitor.yml", "weekly_audit.yml"})


def push_secrets_and_trigger(
    secrets_dict: dict[str, str], trigger_wfs: list[str] | None = None, *, token: str = ""
) -> SecretsResult:
    res: SecretsResult = {"secrets_saved": False, "failed_secrets": {}, "triggered": [], "failed_workflows": []}
    if not secrets_dict:
        return res
    if not _valid_provisioning_token(token):
        res["failed_secrets"].update(dict.fromkeys(secrets_dict, "repository_not_verified"))
        return res
    with _provisioning_session() as session:
        return _provision(session, get_github_repo(), token, secrets_dict, trigger_wfs or [], res)


def _provision(
    session: requests.Session,
    repo: str,
    token: str,
    secrets_dict: dict[str, str],
    trigger_wfs: list[str],
    res: SecretsResult,
) -> SecretsResult:
    failures = res["failed_secrets"]
    if not _github_repo_is_private(repo, token, session):
        failures.update(dict.fromkeys(secrets_dict, "repository_not_verified"))
        return res
    base = f"{GITHUB_API}/repos/{repo}/actions"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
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
    for workflow in trigger_wfs:
        if workflow in _DISPATCHABLE_WORKFLOWS:
            try:
                response = session.post(
                    f"{base}/workflows/{workflow}/dispatches",
                    json={"ref": "main"},
                    headers=headers,
                    timeout=10,
                    allow_redirects=False,
                )
                if response.status_code in (200, 204):
                    res["triggered"].append(workflow)
                    continue
            except requests.RequestException:
                pass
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
    return found or ["Software Engineer", "Technical Support Engineer", "Cloud Security Engineer"]


def infer_experience_and_skills(clean_text: str) -> dict[str, int]:
    low = clean_text.lower()
    m_years = [int(x) for x in re.findall(r"\b(\d{1,2})\+?\s*(?:years|anos)\b", low) if 1 <= int(x) <= 35]
    base_years = max(m_years) if m_years else 3
    catalog = [
        "python",
        "java",
        "typescript",
        "javascript",
        "react",
        "node",
        "golang",
        "rust",
        "c#",
        "sql",
        "oracle",
        "sql server",
        "postgresql",
        "mysql",
        "mongodb",
        "aws",
        "azure",
        "gcp",
        "kubernetes",
        "docker",
        "terraform",
        "linux",
        "splunk",
        "datadog",
        "grafana",
        "prometheus",
        "api",
        "rest api",
        "webhook",
        "jira",
        "confluence",
        "incident response",
        "rca",
        "root cause",
        "troubleshooting",
        "support",
        "escalation",
        "security",
        "cloud security",
        "siem",
        "iam",
        "soar",
        "git",
        "ci/cd",
    ]
    found = {}
    for sk in catalog:
        if re.search(r"\b" + re.escape(sk) + r"\b", low):
            specific = re.search(r"(\d{1,2})\+?\s*(?:years|anos)[^.\n]{0,35}\b" + re.escape(sk) + r"\b", low)
            found[sk] = int(specific.group(1)) if specific else base_years
    return found or {"support": base_years, "troubleshooting": base_years}


def parse_linkedin_connections_csv(raw_bytes: bytes, filename: str) -> dict[str, int]:
    import csv

    if len(raw_bytes) > 10 * 1024 * 1024:
        raise ValueError("Connections file exceeds 10MB limit.")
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
