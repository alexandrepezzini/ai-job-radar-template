"""Verified employer review links with an offline registry lookup."""

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile

STATE_PATH = Path("state/glassdoor_registry.json")
MAX_ENTRIES = 500
_MAX_URL_LENGTH = 512
_MAX_BYTES = MAX_ENTRIES * (2 * _MAX_URL_LENGTH + 16) + 3

# Confirmed against the official company profile title and employer ID on 2026-12-10.
VERIFIED_GLASSDOOR_URLS: dict[str, str] = {
    "atlassian": "https://glassdoor.com/Overview/Working-at-Atlassian-EI_IE115699.11,20.htm",
    "datadog": "https://glassdoor.com/Overview/Working-at-Datadog-EI_IE762009.11,18.htm",
    "gitlab": "https://glassdoor.com/Overview/Working-at-GitLab-EI_IE1296544.11,17.htm",
    "crowdstrike": "https://glassdoor.com/Overview/Working-at-CrowdStrike-EI_IE795976.11,22.htm",
    "cloudflare": "https://glassdoor.com/Overview/Working-at-Cloudflare-EI_IE430862.11,21.htm",
    "stripe": "https://glassdoor.com/Overview/Working-at-Stripe-EI_IE671932.11,17.htm",
    "elastic": "https://glassdoor.com/Overview/Working-at-Elastic-EI_IE751551.11,18.htm",
    "okta": "https://glassdoor.com/Overview/Working-at-Okta-EI_IE444756.11,15.htm",
    "splunk": "https://glassdoor.com/Overview/Working-at-Splunk-EI_IE117313.11,17.htm",
    "palo alto networks": "https://glassdoor.com/Overview/Working-at-Palo-Alto-Networks-EI_IE115142.11,29.htm",
}
_OVERVIEW = re.compile(
    r"https://glassdoor\.(?:com|com\.br)/(?:Overview/Working-at|Vis%C3%A3o-geral/Trabalhar-na)"
    r"-(?P<slug>[A-Za-z0-9-]+)-EI_IE[1-9][0-9]*\.[0-9]+,[0-9]+\.htm"
)
_SUFFIX = re.compile(r"[,]? (?:inc\.?|llc|ltd\.?|corp\.?|s\.?a\.?|ltda\.?)$", re.ASCII)


def safe_glassdoor_url(value: object) -> str | None:
    """Accept only the canonical HTTPS employer-overview URL shape on official hosts."""
    return value if isinstance(value, str) and len(value) <= _MAX_URL_LENGTH and _OVERVIEW.fullmatch(value) else None


def normalize_company_name(company: str) -> str:
    return _SUFFIX.sub("", " ".join(company.lower().replace("-", " ").split()))


def is_exact_company_glassdoor_url(company: str, url: str) -> bool:
    match = _OVERVIEW.fullmatch(url) if safe_glassdoor_url(url) else None
    name = normalize_company_name(company)
    return bool(name and match and name == normalize_company_name(match["slug"]))


def _registry_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate Glassdoor registry entry")
    return data


@lru_cache(maxsize=4)
def _read_registry(path: Path, version: tuple[int, int, int]) -> dict[str, str]:
    if version[2] > _MAX_BYTES:
        raise ValueError("Oversized Glassdoor registry")
    with path.open("rb") as handle:
        raw = handle.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise ValueError("Oversized Glassdoor registry")
    data: object = json.loads(raw, object_pairs_hook=_registry_pairs)
    if not isinstance(data, dict) or len(data) > MAX_ENTRIES:
        raise ValueError("Invalid Glassdoor registry")
    entries: dict[str, str] = {}
    for name, url in data.items():
        if (not isinstance(url, str) or name != normalize_company_name(name)
                or not is_exact_company_glassdoor_url(name, url)):
            raise ValueError("Invalid Glassdoor registry entry")
        entries[name] = url
    return entries


def _load_registry(path: Path) -> dict[str, str]:
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Unsafe Glassdoor registry path")
    try:
        info = path.stat()
    except FileNotFoundError:
        return {}
    if not path.is_file():
        raise ValueError("Invalid Glassdoor registry path")
    return _read_registry(path, (info.st_ino, info.st_mtime_ns, info.st_size))


def record_verified_glassdoor_urls(entries: dict[str, str], path: Path = STATE_PATH) -> int:
    """Append verified mappings atomically. Existing employer IDs are never replaced."""
    saved = _load_registry(path).copy()
    initial = len(saved)
    for company, url in entries.items():
        if len(saved) >= MAX_ENTRIES:
            break
        name = normalize_company_name(company)
        if name not in VERIFIED_GLASSDOOR_URLS and is_exact_company_glassdoor_url(company, url):
            saved.setdefault(name, url)
    if len(saved) == initial:
        return 0
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(saved, handle, sort_keys=True, indent=2)
            handle.write("\n")
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return len(saved) - initial


def resolve_glassdoor_url(company: str) -> str | None:
    """Resolve a verified employer without making a network request."""
    name = normalize_company_name(company)
    if name in VERIFIED_GLASSDOOR_URLS:
        return VERIFIED_GLASSDOOR_URLS[name]
    try:
        return _load_registry(STATE_PATH).get(name)
    except (OSError, ValueError):
        return None
