import os
import re
import io
import base64
import socket
import ipaddress
import subprocess
import sys
from typing import TypedDict
import requests
from pypdf import PdfReader
from nacl import encoding, public

from i18n import PRIVACY_STRINGS

PROTO = "https://"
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
    inj_pats = [
        r"(?i)ignore\s+(?:all\s+)?(?:previous|above|prior)\s+instructions?",
        r"(?i)system\s+(?:prompt|override|command|instruction)",
        r"(?i)you\s+are\s+now\s+(?:a|an|in)\s+",
        r"(?i)disregard\s+(?:your\s+)?(?:rules|instructions)",
        r"(?i)</?(?:system|assistant|user|prompt|instruction|untrusted_data)>",
    ]
    cleaned = text or ""
    for p in inj_pats:
        cleaned = re.sub(p, "[PROMPT_INJECTION_BLOCKED]", cleaned)
    return cleaned[:max_chars].strip()


def validate_and_extract_upload(raw_bytes: bytes, filename: str) -> str:
    if len(raw_bytes) > 5 * 1024 * 1024:
        raise ValueError("File exceeds 5MB security limit.")
    safe_name = os.path.basename(filename or "").lower()
    if safe_name.endswith(".pdf"):
        if not raw_bytes.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF magic bytes.")
        reader = PdfReader(io.BytesIO(raw_bytes))
        if len(reader.pages) > 40:
            raise ValueError("PDF exceeds 40-page limit.")
        raw = "\n".join(p.extract_text() or "" for p in reader.pages)
    elif safe_name.endswith((".md", ".txt")):
        raw = raw_bytes.decode("utf-8", errors="ignore")
    else:
        raise ValueError("Unsupported file extension. Allowed: .pdf, .md, .txt")
    return sanitize_untrusted_text(sanitize_pii(raw))


def is_safe_public_host(hostname: str) -> bool:
    if not hostname:
        return False
    try:
        infos = socket.getaddrinfo(hostname, None)
        if not infos:
            return False
        for _, _, _, _, sockaddr in infos:
            ip = ipaddress.ip_address(sockaddr[0])
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_multicast
                or ip.is_reserved
                or ip.is_unspecified
            ):
                return False
        return True
    except Exception:
        return False


def get_github_repo_and_token() -> tuple[str, str]:
    # Use the caller's Git installation, including its configured credential helper.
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
        if not match:
            return "", ""
        repo = match.group(1)
        cred = subprocess.check_output(
            ["git", "credential", "fill"],  # noqa: S607
            input=f"protocol=https\nhost=github.com\npath={repo}.git\n\n".encode(),
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            stderr=subprocess.DEVNULL,
            timeout=10,
        ).decode()
        tok = next((line.split("=", 1)[1] for line in cred.splitlines() if line.startswith("password=")), "")
        return repo, tok
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return "", ""


def _github_repo_is_private(repo: str, token: str) -> bool:
    if (
        not re.fullmatch(_REPO_NAME, repo)
        or repo.rsplit("/", 1)[-1] in (".", "..")
        or repo.lower() == TEMPLATE_REPO
        or not token.strip()
    ):
        return False
    try:
        response = requests.get(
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


def verify_private_repo_guard() -> bool:
    """Allow setup only for an authenticated and confirmed private GitHub origin."""
    if _github_repo_is_private(*get_github_repo_and_token()):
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
    triggered: list[str]


def push_secrets_and_trigger(secrets_dict: dict[str, str], trigger_wfs: list[str] | None = None) -> SecretsResult:
    repo, tok = get_github_repo_and_token()
    res: SecretsResult = {"secrets_saved": False, "triggered": []}
    if not repo or not tok or "alexandrepezzini/ai-job-radar-template" in repo:
        return res
    base = PROTO + ".".join(["api", "github", "com"]) + f"/repos/{repo}/actions"
    hdr = {"Authorization": f"token {tok}", "Accept": "application/vnd.github.v3+json"}
    try:
        pk = requests.get(f"{base}/secrets/public-key", headers=hdr, timeout=10).json()
        box = public.SealedBox(public.PublicKey(pk["key"].encode(), encoding.Base64Encoder))
        for k, v in secrets_dict.items():
            if not v:
                continue
            enc = base64.b64encode(box.encrypt(v.encode())).decode()
            requests.put(
                f"{base}/secrets/{k}", headers=hdr, json={"encrypted_value": enc, "key_id": pk["key_id"]}, timeout=10
            )
        res["secrets_saved"] = True
        for wf in trigger_wfs or []:
            r = requests.post(f"{base}/workflows/{wf}/dispatches", headers=hdr, json={"ref": "main"}, timeout=10)
            if r.status_code in (200, 204):
                res["triggered"].append(wf)
    except Exception:
        # Preserve partial results without reporting credential-bearing exception details.
        return res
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
