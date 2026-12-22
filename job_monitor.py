import os
import re
import sys
import json
import time
import math
from random import SystemRandom
import hashlib
import logging
from pathlib import Path
import threading
import urllib.parse
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Mapping
from functools import lru_cache
from typing import Any, Literal, NotRequired, TypedDict, TypeGuard
from urllib.robotparser import RobotFileParser
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import html as html_lib
from _thread import LockType
from dataclasses import dataclass
from datetime import datetime, UTC
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import requests
from bs4 import BeautifulSoup, Tag

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ats_adapters
import batch_staging
import board_health
import company_catalog
import config as cfg
from career_pages_registry import (
    MAX_ACTIVE_COMPANIES, company_key, extract_schema_org_jobpostings, is_paused,
    load_career_pages, public_company_host,
)
from core_setup import enforce_private_actions_guard
from glassdoor_registry import resolve_glassdoor_url
from outbound_https import USER_AGENT, DirectHTTPSClient, HostPolicy, OutboundPolicyError, https_target
from i18n import JOB_ALERT_LABELS, MONITOR_STRINGS, SCAN_DIAGNOSTIC_LABELS
from matches_export import (
    MATCHES_PATH, DiagnosticRow, ScanDiagnostics, ScanFunnel, clean_connection_names, export_enabled,
    is_diagnostic_skill, job_description_excerpt, utc_timestamp, write_matches,
)
from resume_optimizer import UNREDACTED_RESUME_HEADER
from seen_jobs_state import SOURCE_HEALTH, retain_seen_jobs

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("job_monitor")
PROTO = "https://"


ATS_API_HOSTS = {
    "greenhouse": "boards-api.greenhouse.io",
    "greenhouse_eu": "boards-api.eu.greenhouse.io",
    "lever": "api.lever.co",
    "lever_eu": "api.eu.lever.co",
    "ashby": "api.ashbyhq.com",
    "smartrecruiters": "api.smartrecruiters.com",
    "workable": "apply.workable.com",
    "inhire": "api.inhire.app",
    "sigma_sitemap": "career.sigma.software",
    "amazon_jobs": "www.amazon.jobs",
    "atlassian_careers": "www.atlassian.com",
    "remoteok": "remoteok.com",
    "weworkremotely": "weworkremotely.com",
    "jobicy": "jobicy.com",
    "remotive": "remotive.com",
    "himalayas": "himalayas.app",
    "linkedin": "www.linkedin.com",
}
WORKDAY_HOSTS = frozenset({
    "kyndryl.wd5.myworkdayjobs.com",
    "paloaltonetworks.wd5.myworkdayjobs.com",
    "crowdstrike.wd5.myworkdayjobs.com",
    "zendesk.wd1.myworkdayjobs.com",
})
_SERVICE_HOSTS = WORKDAY_HOSTS | {"api.telegram.org"}
# Separate content fetching from the exact policy for application POSTs.
_PUBLIC_CLIENT = DirectHTTPSClient()
SESSION = DirectHTTPSClient(_SERVICE_HOSTS.__contains__)


def is_ats_host(provider: str, host: str) -> bool:
    """Match one source's actual request host, not arbitrary job/application URLs."""
    if provider == "workday":
        return host in WORKDAY_HOSTS
    if provider == "gupy":
        # Includes portal.gupy.io and job URLs with exactly one tenant label.
        return host.endswith(".gupy.io") and host.count(".") == 2
    if provider == "recruitee":
        return host.endswith(".recruitee.com") and host.count(".") == 2
    if provider == "deel_careers":
        return host in {"www.deel.com", "jobs.deel.com"}
    return ATS_API_HOSTS.get(provider) == host


DOMAIN_DELAYS = {
    ".".join(["www", "linkedin", "com"]): (2.8, 4.8),
    "weworkremotely.com": (1.0, 1.8),
    "remoteok.com": (1.0, 1.8),
    "jobicy.com": (1.0, 1.8),
    "api.ashbyhq.com": (0.25, 0.50),
    "apply.workable.com": (0.45, 0.90),
    "api.inhire.app": (0.30, 0.60),
    "www.amazon.jobs": (0.80, 1.40),
    "career.sigma.software": (0.35, 0.70),
    "www.atlassian.com": (0.35, 0.70),
    "www.deel.com": (0.40, 0.80),
    "jobs.deel.com": (0.35, 0.70),
}
MAX_CONSECUTIVE_429_PER_HOST = 4
MAX_TOTAL_429_PER_HOST = 10
_DOMAIN_LOCKS: dict[str, LockType] = {}
_DOMAIN_LAST_CALL: dict[str, float] = {}
_GLOBAL_LOCK = threading.Lock()
RATE_LIMIT_STATS: Counter[str] = Counter()
_HOST_CONSECUTIVE_429: Counter[str] = Counter()
_HOST_TOTAL_429: Counter[str] = Counter()
_CIRCUIT_OPEN_HOSTS: set[str] = set()
_JITTER = SystemRandom()  # Timing only, never used for security decisions.


def reset_host_circuit_breakers() -> None:
    """Clear per-host consecutive and cumulative 429 circuit breakers between runs/batches."""
    with _GLOBAL_LOCK:
        _HOST_CONSECUTIVE_429.clear()
        _HOST_TOTAL_429.clear()
        _CIRCUIT_OPEN_HOSTS.clear()


def _record_host_status(host: str, status_code: int) -> bool:
    """Record host HTTP status; return True if this call leaves the host circuit breaker open."""
    with _GLOBAL_LOCK:
        if status_code in (429, 999):
            RATE_LIMIT_STATS[f"{host}:{status_code}"] += 1
            _HOST_CONSECUTIVE_429[host] += 1
            _HOST_TOTAL_429[host] += 1
            consecutive_hit = _HOST_CONSECUTIVE_429[host] >= MAX_CONSECUTIVE_429_PER_HOST
            cumulative_hit = _HOST_TOTAL_429[host] >= MAX_TOTAL_429_PER_HOST
            if (consecutive_hit or cumulative_hit) and host not in _CIRCUIT_OPEN_HOSTS:
                _CIRCUIT_OPEN_HOSTS.add(host)
                reason = (
                    f"{MAX_CONSECUTIVE_429_PER_HOST} consecutive"
                    if consecutive_hit
                    else f"{_HOST_TOTAL_429[host]} cumulative"
                )
                logger.warning(
                    "[CIRCUIT BREAKER] %s suspended after %s %d responses",
                    host, reason, status_code,
                )
        else:
            # Intermittent 200s clear only the consecutive streak, never the cumulative run cap.
            _HOST_CONSECUTIVE_429.pop(host, None)
        return host in _CIRCUIT_OPEN_HOSTS


def safe_get(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float = 15,
    max_retries: int = 3,
    *,
    ats: str | None = None,
    host_policy: HostPolicy | None = None,
    allow_redirects: bool = True,
    same_origin: bool = False,
    return_rate_limit_response: bool = False,
) -> requests.Response | None:
    """Fetch public HTTPS. An ATS or custom host policy is enforced on every hop."""
    def allowed(host: str) -> bool:
        return (ats is None or is_ats_host(ats, host)) and (host_policy is None or host_policy(host))

    try:
        _, host, _ = https_target(url, allowed)
    except OutboundPolicyError:
        return None
    with _GLOBAL_LOCK:
        if host in _CIRCUIT_OPEN_HOSTS:
            return None
        lock = _DOMAIN_LOCKS.setdefault(host, threading.Lock())
    min_d, max_d = DOMAIN_DELAYS.get(host, (0.25, 0.65))
    attempts = min(max_retries, 3)
    for attempt in range(attempts):
        with _GLOBAL_LOCK:
            if host in _CIRCUIT_OPEN_HOSTS:
                return None
        with lock:
            now = time.monotonic()
            wait = _JITTER.uniform(min_d, max_d) - (now - _DOMAIN_LAST_CALL.get(host, 0.0))
            if wait > 0:
                time.sleep(wait)
            _DOMAIN_LAST_CALL[host] = time.monotonic()
        req_headers = headers or {}
        backoff = min(15.0, (2**attempt) * 4.0)
        try:
            r = _PUBLIC_CLIENT.get(
                url, headers=req_headers, timeout=timeout, host_policy=allowed,
                allow_redirects=allow_redirects, same_origin=same_origin,
            )
            breaker_open = _record_host_status(host, r.status_code)
            if r.status_code not in (429, 999, 500, 502, 503, 504):
                return r
            if r.status_code in (429, 999):
                if breaker_open:
                    return r if return_rate_limit_response else None
                # Preserve the existing rate-limit backoff for retries, including LinkedIn.
                backoff = min(30.0, backoff + _JITTER.uniform(1.5, 3.5))
                if attempt + 1 < attempts:
                    logger.warning("[RATE LIMIT %s] %s: waiting %.1fs", r.status_code, host, backoff)
                elif return_rate_limit_response:
                    return r
            elif attempt == attempts - 1:
                return r
        except (OutboundPolicyError, requests.exceptions.InvalidHeader):
            return None
        except (requests.RequestException, OSError) as exc:
            if attempt == attempts - 1:
                logger.warning("[HTTP ERROR] %s: %s", host, type(exc).__name__)
        if attempt + 1 < attempts:
            time.sleep(backoff)
    return None


def safe_post(
    url: str,
    *,
    json_body: object = None,
    headers: Mapping[str, str] | None = None,
    timeout: float = 15,
    max_retries: int = 2,
    ats: str | None = None,
    host_policy: HostPolicy | None = None,
    allow_redirects: bool = False,
) -> requests.Response | None:
    """POST JSON via DirectHTTPSClient under domain locks, backoff, and 429 circuit breaker."""
    _ = allow_redirects

    def allowed(host: str) -> bool:
        return (ats is None or is_ats_host(ats, host)) and (host_policy is None or host_policy(host))

    try:
        _, host, _ = https_target(url, allowed)
    except OutboundPolicyError:
        return None
    with _GLOBAL_LOCK:
        if host in _CIRCUIT_OPEN_HOSTS:
            return None
        lock = _DOMAIN_LOCKS.setdefault(host, threading.Lock())
    min_d, max_d = DOMAIN_DELAYS.get(host, (0.25, 0.65))
    attempts = min(max(1, max_retries), 3)
    for attempt in range(attempts):
        with _GLOBAL_LOCK:
            if host in _CIRCUIT_OPEN_HOSTS:
                return None
        with lock:
            now = time.monotonic()
            wait = _JITTER.uniform(min_d, max_d) - (now - _DOMAIN_LAST_CALL.get(host, 0.0))
            if wait > 0:
                time.sleep(wait)
            _DOMAIN_LAST_CALL[host] = time.monotonic()
        backoff = min(15.0, (2**attempt) * 4.0)
        try:
            r = _PUBLIC_CLIENT.post(
                url,
                json=json_body,
                headers=headers or {},
                timeout=timeout,
                host_policy=allowed,
                allow_redirects=False,
            )
            breaker_open = _record_host_status(host, r.status_code)
            if r.status_code not in (429, 999, 500, 502, 503, 504):
                return r
            if r.status_code in (429, 999):
                if breaker_open:
                    return r
                backoff = min(30.0, backoff + _JITTER.uniform(1.5, 3.5))
                if attempt + 1 < attempts:
                    logger.warning("[RATE LIMIT %s] %s: waiting %.1fs", r.status_code, host, backoff)
                else:
                    return r
            elif attempt == attempts - 1:
                return r
        except (OutboundPolicyError, requests.exceptions.InvalidHeader):
            return None
        except (requests.RequestException, OSError) as exc:
            if attempt == attempts - 1:
                logger.warning("[HTTP ERROR] %s: %s", host, type(exc).__name__)
        if attempt + 1 < attempts:
            time.sleep(backoff)
    return None


def load_seen_jobs(fp=cfg.SEEN_JOBS_PATH):
    if not os.path.exists(fp):
        return {}
    try:
        with open(fp, encoding="utf-8") as f:
            seen = json.load(f)
    except Exception:
        return {}
    return retain_seen_jobs(seen, datetime.now(UTC)) if isinstance(seen, dict) else {}


def seen_job_record(company: str, title: str) -> dict[str, str]:
    now = datetime.now(UTC).isoformat()
    return {"company": company, "title": title, "ts": now, "first_seen": now}


def save_seen_jobs(seen, fp=cfg.SEEN_JOBS_PATH):
    tmp = f"{fp}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(seen, f, ensure_ascii=False, indent=2)
    os.replace(tmp, fp)


def _normalized_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


def compute_job_hash(company: str, title: str) -> str:
    """Reproduce the historic title-only hash for retained seen-job lookups."""
    identity = json.dumps((_normalized_text(company), _normalized_text(title)), ensure_ascii=False)
    return hashlib.sha256(identity.encode()).hexdigest()


_POSTING_TRACKERS = {"fbclid", "gclid", "dclid", "msclkid", "gh_src", "trk", "trackingid"}
_GENERIC_POSTING_PATHS = {
    "", "job", "jobs", "career", "careers", "vacancies", "openings", "search", "apply", "role", "roles",
}


def _posting_id(value: object) -> str:
    if type(value) is int and value > 0:
        return str(value)
    return value.strip() if isinstance(value, str) else ""


def _board_url_identity(host: str, path: str) -> tuple[str, ...] | None:
    if host in {"boards.greenhouse.io", "job-boards.greenhouse.io", "boards.eu.greenhouse.io",
                "job-boards.eu.greenhouse.io"}:
        match = re.fullmatch(r"/([a-zA-Z0-9_-]+)/jobs/([0-9]+)", path)
        if match:
            return "id", "Greenhouse", match[1].lower(), match[2]
    if host in {"jobs.lever.co", "jobs.eu.lever.co"}:
        match = re.fullmatch(r"/([a-zA-Z0-9_-]+)/([a-fA-F0-9-]{36})(?:/apply)?", path)
        if match:
            return "id", "Lever", match[1].lower(), match[2].lower()
    return None


def _posting_url_identity(url: str) -> tuple[str, ...] | None:
    """Canonicalize for hashing only; this neither authorizes nor requests the URL."""
    if not url or any(char.isspace() or not char.isprintable() for char in url):
        return None
    try:
        parts = urllib.parse.urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"} or not host or parts.username is not None:
        return None
    path = parts.path.rstrip("/")
    if port in {None, 443 if parts.scheme == "https" else 80}:
        if board_identity := _board_url_identity(host, path):
            return board_identity
        port = None
    # Keep unknown parameters intact, including the order of repeated keys.
    query = sorted(
        (part for part in parts.query.split("&") if part and not (
            (key := urllib.parse.unquote_plus(part.partition("=")[0]).lower()).startswith("utm_")
            or key in _POSTING_TRACKERS
        )), key=lambda part: part.partition("=")[0],
    )
    if not query and path.rpartition("/")[2].lower() in _GENERIC_POSTING_PATHS:
        return None
    return "url", parts.scheme, host, str(port or ""), path, "&".join(query)


def compute_posting_hash(job: Mapping[str, object]) -> str:
    """Return the same versioned posting key for the audit, monitor, and seen state."""
    provider, board = (_source_text(job.get(key)).strip() for key in ("source", "posting_board"))
    posting_id = _posting_id(job.get("posting_id"))
    identity: tuple[str, ...] | None = ("id", provider, board, posting_id) if provider and posting_id else None
    if identity is None and not job.get("generic_url"):
        identity = _posting_url_identity(_source_text(job.get("url")).strip())
    if identity is None:
        identity = ("fields", *(_normalized_text(_source_text(job.get(key))) for key in (
            "company", "title", "location",
        )))
    payload = json.dumps(("posting-v1", *identity), ensure_ascii=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def compute_legacy_job_hash(company: str, title: str) -> str:
    """Reproduce the previous identity for retained seen-job lookups only."""
    base_c = re.sub(r"\([^)]*\)", "", company.lower())
    clean_c = re.sub(r"(?:inc|llc|ltd|corp|corporation|sa|s\.a\.|ltda|group|brasil|brazil)\b", "", base_c)
    return hashlib.sha256(
        f"{re.sub(r'[^a-z0-9]', '', clean_c)}::{re.sub(r'[^a-z0-9]', '', title.lower())}".encode()
    ).hexdigest()


def was_job_seen(seen: Mapping[str, object], company: str, title: str, *, job_hash: str | None = None) -> bool:
    """Look up a posting and both historic title keys, without refreshing them."""
    return (job_hash is not None and job_hash in seen) or (
        compute_job_hash(company, title) in seen or compute_legacy_job_hash(company, title) in seen
    )


def clean_html(raw):
    if not raw:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html_lib.unescape(raw))).strip()


_DESCRIPTION_TAG = re.compile(r"</?(?P<name>[a-zA-Z][\w:-]*)(?=[\s/>])[^>]*>|<[^>]+>")
_DESCRIPTION_BLOCKS = frozenset({
    "address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt", "footer", "h1", "h2", "h3",
    "h4", "h5", "h6", "header", "hr", "li", "main", "ol", "p", "pre", "section", "table", "tr", "ul",
})


def clean_description(raw: str) -> str:
    """Keep plain-text and HTML block boundaries, but retain legacy spacing around inline tags."""
    text = _DESCRIPTION_TAG.sub(
        lambda tag: "\n" if (tag["name"] or "").lower() in _DESCRIPTION_BLOCKS else " ",
        html_lib.unescape(raw),
    )
    return "\n".join(line for raw_line in text.splitlines() if (line := " ".join(raw_line.split())))


def _parsed_description(soup: Tag) -> str:
    # The full page already has a DOM; preserve its visible text extraction (including script/style exclusion).
    for tag in soup.find_all(_DESCRIPTION_BLOCKS):
        tag.insert_before("\n")
        tag.insert_after("\n")
    return clean_description(soup.get_text(" "))


def lexical_posting_text(title: str, description: str | None) -> str:
    return f"{title}\n{' '.join((description or '').split())}"


def is_within_max_age(dt, *, now: datetime | None = None):
    if not dt:
        return True
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return ((now if now is not None else datetime.now(UTC)) - dt).days <= cfg.MAX_JOB_AGE_DAYS


# Consume foreign symbols/prefixes atomically so a bare dollar cannot match inside them.
_CURRENCY = r"(?:[a-z]{1,3}\$|[$€£¥₹₩₽₫₱]|USD|BRL|MXN|CAD|AUD|EUR|GBP|INR|JPY|NZD|HKD|SGD|ARS|CLP|COP|CHF|CNY)"
_AMOUNT = r"\d+(?:[.,]\d+)*"
_SALARY = re.compile(
    rf"(?<!\w)(?P<currency>{_CURRENCY})\s*(?P<low>{_AMOUNT})"
    rf"(?:\s*(?P<low_k>k)\b)?"
    rf"(?:\s*(?:[-–—]|\bto\b|\ba\b)\s*(?P<upper_currency>{_CURRENCY})?\s*"
    rf"(?P<high>{_AMOUNT})(?:\s*(?P<high_k>k)\b)?)?"
    r"(?:\s*(?:/\s*|per\s+|por\s+)?(?P<period>per\s+annum|annum|year|yr|ano|annual|anual|"
    r"hour|hr|hora|month|mo|mês|mes|mensal)\b)?",
    re.IGNORECASE,
)
_CURRENCY_CODE = re.compile(rf"\s*({_CURRENCY})(?!\w)", re.I)
_EXTRA_PAY = r"(?:stipend|bolsa|bonus|bônus)"


def _salary_currency(token: str) -> str | None:
    token = token.upper()
    if token in {"USD", "US$", "$"}:
        return "USD"
    if token in {"BRL", "R$"}:
        return "BRL"
    return None


def _salary_number(number: str, currency: str) -> float:
    group, decimal = (".", ",") if currency == "BRL" else (",", ".")
    group_pattern, decimal_pattern = re.escape(group), re.escape(decimal)
    if not re.fullmatch(rf"(?:\d+|\d{{1,3}}(?:{group_pattern}\d{{3}})+)(?:{decimal_pattern}\d+)?", number):
        raise ValueError("Invalid salary amount")
    return float(number.replace(group, "").replace(decimal, "."))


def assess_salary(text: str | None) -> tuple[bool | None, str]:
    """Return (meets minimum, monthly estimate), using the upper end for ranges and None for unknown."""
    monthly: dict[str, list[float]] = {"BRL": [], "USD": []}
    if not text:
        return None, "Not disclosed"
    for match in _SALARY.finditer(text):
        before, after = text[:match.start()], text[match.end():]
        if re.match(r"\w|[.,]+(?=\d)|[^\S\n]+\d", after) or (
            not match["period"] and re.match(r"[^\S\n]*(?:/|(?:per|por)\b)", after, re.I)
        ) or (
            not match["high"] and re.match(rf"\s*(?:[-–—]|\bto\b|\ba\b)\s*{_CURRENCY}", after, re.I)
        ):
            # Do not infer a rate from a partial number, suffix, or unsupported explicit period.
            continue
        symbol = match["currency"]
        # A bare dollar can be qualified by a currency code before or after it.
        if symbol == "$":
            prefix = re.search(rf"(?<!\w)({_CURRENCY})\s*$", before, re.I)
            suffix = _CURRENCY_CODE.match(after)
            symbol = prefix[1] if prefix else suffix[1] if suffix else symbol
        currency = _salary_currency(symbol)
        upper_token = match["upper_currency"]
        if currency is None or (upper_token not in (None, "$") and _salary_currency(upper_token) != currency):
            continue
        try:
            low = _salary_number(match["low"], currency)
            amount = _salary_number(match["high"], currency) if match["high"] else low
        except ValueError:
            continue
        if not math.isfinite(low) or low <= 0 or not math.isfinite(amount) or amount <= 0:
            continue
        if match["high_k"] or (match["low_k"] and (not match["high"] or amount < 1000)):
            amount *= 1000
        period = (match["period"] or "").lower()
        if amount < 1000 and (
            re.search(rf"\b{_EXTRA_PAY}\b[^\w\n]{{0,8}}$", before, re.I)
            or re.match(rf"[^\w\n]{{0,8}}{_EXTRA_PAY}\b", after, re.I)
        ):
            continue
        if period in {"hour", "hr", "hora"} or (not period and currency == "USD" and amount < 300):
            amount *= 160
        elif period in {"per annum", "annum", "year", "yr", "ano", "annual", "anual"} or (
            not period and currency == "USD" and amount >= 25000
        ):
            amount /= 12
        if math.isfinite(amount):
            monthly[currency].append(amount)
    for currency, floor, symbol in (("BRL", cfg.MIN_SALARY_BRL, "R$"), ("USD", cfg.MIN_SALARY_USD, "US$")):
        if monthly[currency]:
            amount = max(monthly[currency])
            return amount >= floor, f"{symbol} {amount:,.0f}/mo"
    return None, "Not disclosed"


def parse_salary_and_validate(text: str | None) -> tuple[bool, str]:
    """Keep the legacy bool/label API, where unknown was treated as not failing the floor."""
    meets_minimum, amount = assess_salary(text)
    return meets_minimum is not False, amount


def _salary_display(text: str | None, strings: Mapping[str, str]) -> str:
    meets_minimum, amount = assess_salary(text)
    if meets_minimum is None:
        return strings["salary_unknown"]
    return strings["salary_meets" if meets_minimum else "salary_below"].format(amount=amount)


# Interpret IST as India Standard Time; it can also mean Irish or Israel Standard Time.
_REGIONAL_ZONES = {
    "ET": ("America/New_York", -5), "CT": ("America/Chicago", -6),
    "MT": ("America/Denver", -7), "PT": ("America/Los_Angeles", -8),
    "IST": ("Asia/Kolkata", 5.5), "JST": ("Asia/Tokyo", 9),
}
# Explicit standard/daylight abbreviations (EST/EDT etc.) retain their named offset.
_TZ_NAMES = "|".join(sorted((cfg.TZ_OFFSETS.keys() | _REGIONAL_ZONES.keys()) - {"UTC", "GMT"}))
_TZ_TOKEN = re.compile(rf"\b(?:(?:UTC|GMT)(?:[+-]\d{{1,2}}(?::\d{{2}})?)?|{_TZ_NAMES})\b", re.I)
_SHIFT = re.compile(
    r"\b(?P<start>\d{1,2})(?::(?P<start_min>[0-5]\d))?\s*(?P<start_ap>am|pm)?"
    r"\s*(?:[-–—]|\bto\b)\s*(?P<end>\d{1,2})(?::(?P<end_min>[0-5]\d))?\s*(?P<end_ap>am|pm)?\b",
    re.I,
)
_SHIFT_CONTEXT = re.compile(r"\b(?:shift|hours|schedule|horário|horario|turno)\b", re.I)
_OVERLAP_CONTEXT = re.compile(r"\boverlap\b", re.I)


def _shift_hours(match: re.Match[str]) -> tuple[float, float] | None:
    start, end = int(match["start"]), int(match["end"])
    start_ap, end_ap = (match["start_ap"] or "").lower(), (match["end_ap"] or "").lower()
    if start > 23 or end > 23 or (start_ap and not 1 <= start <= 12) or (end_ap and not 1 <= end <= 12):
        return None
    if start_ap:
        start = start % 12 + (12 if start_ap == "pm" else 0)
    if end_ap:
        end = end % 12 + (12 if end_ap == "pm" else 0)
        if not start_ap and end_ap == "pm" and 1 <= start <= 12 and start < int(match["end"]):
            start = start % 12 + 12
    elif start_ap and 1 <= end <= 12:
        end = end % 12 + (12 if start_ap == "pm" else 0)
        if end <= start:
            end = (end + 12) % 24
    elif not start_ap and not match["start_min"] and not match["end_min"] and 1 <= end < start <= 12:
        end += 12  # Conventional shorthand such as "9-5 ET".
    return start + int(match["start_min"] or 0) / 60, end + int(match["end_min"] or 0) / 60


def _timezone_offset(token: str, now: datetime) -> float | None:
    if token.startswith(("UTC+", "UTC-", "GMT+", "GMT-")):
        hours, _, minutes = token[4:].partition(":")
        if int(hours) > 14 or int(minutes or 0) >= 60 or (int(hours) == 14 and int(minutes or 0)):
            return None
        offset = int(hours) + int(minutes or 0) / 60
        return -offset if token[3] == "-" else offset
    if token in _REGIONAL_ZONES:
        zone, fallback = _REGIONAL_ZONES[token]
        try:
            offset_td = now.astimezone(ZoneInfo(zone)).utcoffset()
        except ZoneInfoNotFoundError:
            return fallback
        if offset_td is not None:
            return offset_td.total_seconds() / 3600
    return float(cfg.TZ_OFFSETS[token])


def _is_within_window(start_local: float, end_local: float) -> bool:
    start, end = float(cfg.ALLOWED_START_HOUR), float(cfg.ALLOWED_END_HOUR)
    duration = (end_local - start_local) % 24
    available = end - start if end >= start else (end - start) % 24
    return 0 < duration and round((start_local - start) % 24 + duration, 8) <= available


def _clock_label(hours: float) -> str:
    hour, minute = divmod(round(hours * 60), 60)
    return f"{hour:02d}:{minute:02d}"


def analyze_and_validate_schedule(text: str | None, *, now: datetime | None = None) -> tuple[bool, str]:
    for clause in re.split(r"[!;?\n]|\.(?=\s|$)", text or ""):
        zones = list(_TZ_TOKEN.finditer(clause))
        for shift in _SHIFT.finditer(clause):
            hours = _shift_hours(shift)
            if hours is None or not zones:
                continue
            nearest = min(zones, key=lambda tz: max(tz.start() - shift.end(), shift.start() - tz.end(), 0))
            left, right = min(shift.start(), nearest.start()), max(shift.end(), nearest.end())
            preceding = clause[:left]
            contexts = list(_SHIFT_CONTEXT.finditer(preceding))
            overlaps = list(_OVERLAP_CONTEXT.finditer(preceding))
            if (overlaps and (not contexts or overlaps[-1].start() > contexts[-1].start())) or _OVERLAP_CONTEXT.search(
                clause[left:right]
            ):
                continue
            between = clause[shift.end():nearest.start()] if shift.end() <= nearest.start() else (
                clause[nearest.end():shift.start()]
            )
            if re.search(r"\d|\b(?:years?|anos?)\b", between, re.I):
                continue
            if len(between) > 12 and (not contexts or left - contexts[-1].end() > 25):
                continue
            token = nearest[0].upper()
            job_offset = _timezone_offset(token, now if now is not None else datetime.now(UTC))
            if job_offset is None:
                continue
            local_offset = float(cfg.LOCAL_UTC_OFFSET)
            delta = local_offset - job_offset
            local_start, local_end = ((hour + delta) % 24 for hour in hours)
            offset_label = f"{'-' if local_offset < 0 else '+'}{_clock_label(abs(local_offset))}"
            label = f"{_clock_label(local_start)}-{_clock_label(local_end)} (UTC{offset_label}, from {token})"
            if not _is_within_window(local_start, local_end):
                return False, f"Outside availability window: {label}"
            return True, label
    return True, "Flexible / async timezone"


_REGION_ALIASES = (
    {"us", "usa", "u.s.", "u.s.a.", "united states", "united states of america"},
    {"uk", "u.k.", "united kingdom", "great britain"},
    {"eu", "european union"}, {"brazil", "brasil"},
    {"latam", "latin america", "america latina"},
    {"apac", "asia pacific", "asia-pacific"},
)
_REGION_ONLY = re.compile(
    r"(?<!\w)(?P<region>united states(?: of america)?|us|usa|u\.s\.|united kingdom|uk|"
    r"european union|eu|emea|europe|canada|india|apac|brazil|brasil|latin america|latam|mexico)\s+only\b"
)


def _has_phrase(text: str, phrase: str) -> bool:
    return bool(phrase and re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text))


def _region_names(target_region: str | None) -> set[str]:
    target = _normalized_text(target_region or "")
    return next((aliases for aliases in _REGION_ALIASES if target in aliases), {target} if target else set())


def passes_mandatory_filters(
    title: str, location: str | None, description: str | None, *, target_region: str | None = None,
    now: datetime | None = None, skip_role_scope: bool = False,
) -> tuple[bool, str]:
    tl, ll, dl = title.lower(), _normalized_text(location or ""), (description or "").lower()
    regions = _region_names(target_region)
    title_reason = cfg.title_rejection_reason(title)
    if title_reason is not None and not (skip_role_scope and title_reason == "Outside target role scope"):
        return False, title_reason
    if cfg.TECH_ANCHORS and not any(skill_pattern(ta).search(description or "") for ta in cfg.TECH_ANCHORS):
        return False, "Missing domain technical anchors"
    restricted = {match["region"] for match in _REGION_ONLY.finditer(ll)}
    if restricted and not restricted.intersection(regions):
        return False, f"Blocked location: {ll}"
    for blocked in cfg.BLOCKED_LOCATIONS:
        if not _has_phrase(ll, blocked) or any(_has_phrase(blocked, region) for region in restricted & regions):
            continue
        # An explicit requirement must match the configured region, not a trailing
        # mention of another place or a vague "worldwide" label.
        if blocked == "only open to candidates in" and any(
            _has_phrase(ll, f"{blocked} {region}") for region in regions
        ):
            continue
        if blocked in {"must be located in the us", "must reside in the us"} and "us" in regions:
            continue
        return False, f"Blocked location: {ll}"
    for vp in cfg.VISA_BLOCK_PATTERNS:
        if re.search(vp, dl):
            return False, "Visa/citizenship restriction"
    if any(h in ll for h in ["hybrid", "híbrido", "hibrido", "on-site", "onsite", "presencial"]):
        return False, "Hybrid / on-site model"
    rem_header = any(w in f"{tl} {ll}" for w in ["remote", "remoto", "teletrabalho", "home office", "anywhere"])
    rem_body = any(w in dl for w in ["100% remoto", "trabalho remoto", "fully remote", "remote-first", "100% remote"])
    if not (rem_header or rem_body):
        return False, "No explicit remote indicator"
    allowed = regions | set(cfg.ALLOWED_REMOTE_LOCATIONS)
    geo = any(_has_phrase(f"{ll} {_normalized_text(tl)}", _normalized_text(region)) for region in allowed) or (
        ll in {"remote", "remoto", "home office", "anywhere"}
        and any(_has_phrase(_normalized_text(dl[:1500]), _normalized_text(region)) for region in allowed)
    )
    if not geo:
        return False, "Outside allowed remote regions"
    tz_ok, tz_info = analyze_and_validate_schedule(description, now=now)
    if not tz_ok:
        return False, tz_info
    # Keep the second return value for callers, but salary never rejects a posting.
    return True, assess_salary(description)[1]


def get_full_resume_text() -> str:
    """Return the resume loaded by cfg.load_runtime_profile, without rereading it."""
    return cfg.RESUME_PROFILE_TEXT.removeprefix(UNREDACTED_RESUME_HEADER)


def compute_lexical_overlap(d1: str, d2: str) -> float:
    """Score unigram/bigram overlap with the existing normalized BM25-style formula."""
    def tokenize(txt):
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
    return min(1.0, (score / max_possible) * 1.8) if max_possible > 0 else 0.0


compute_tfidf_cosine = compute_lexical_overlap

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
    "responsibilities": (
        "responsibilities", "key responsibilities", "job responsibilities", "duties",
        "what you'll do", "what you will do",
        "responsabilidades", "principais responsabilidades", "atribuições", "atividades",
        "responsabilidades e atribuições", "o que você vai fazer", "o que você fará", "qué harás", "lo que harás",
        "funciones", "responsabilidades principales", "responsabilidades del puesto",
    ),
    "ignored": (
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
# Accept list numbers, markup and common emoji prefixes, but only at the start of a line.
_SECTION_HEADING = re.compile(
    rf"^(?:\d+[.)] +|[#*>•_–—\u2600-\u27bf\U0001f000-\U0001faff\ufe0f\u200d-] *)*"
    rf"(?P<label>{_HEADING_LABELS})(?:[*_]+)? *(?=$|:)"
)
_LEGACY_PREFERRED = re.compile(r"nice to have|preferred qualifications|bonus points|diferenciais", re.I)


def _split_job_sections(description: str) -> tuple[dict[str, list[str]], set[str]]:
    sections: dict[str, list[str]] = {key: [] for key in _SECTION_HEADINGS}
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
    return sections, found


def _job_skill_sections(title: str, description: str) -> tuple[str, str]:
    sections, found = _split_job_sections(description)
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


def check_exp(text: str, skill: str) -> bool:
    aliases = cfg.skill_alias_index()
    key = cfg.canonical_skill(skill, aliases)
    years = cfg.canonical_experience(cfg.USER_EXPERIENCE_YEARS, aliases).get(key)
    return _meets_experience(text, _skill_patterns(key, aliases), years)


def evaluate_job_fit(title: str, description: str | None, *, resume_text: str | None = None):
    req_b, pref_b = _job_skill_sections(title, description or "")
    aliases = cfg.skill_alias_index()
    experience = cfg.canonical_experience(cfg.USER_EXPERIENCE_YEARS, aliases)
    weights: dict[str, float] = {}
    for skill, weight in cfg.SKILL_WEIGHTS.items():
        key = cfg.canonical_skill(skill, aliases)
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
    tf = min(1.0, compute_lexical_overlap(get_full_resume_text() if resume_text is None else resume_text, ft))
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


type DescriptionKind = Literal["description", "title_location_only", "missing"]


class BoardFailure(TypedDict):
    slug: str
    status: str


_BOARD_FAILURE_LIMIT = 10
_INCOMPLETE_STOPS = frozenset({
    "page_cap", "query_cap", "detail_cap", "result_cap", "time_cap", "repeated_page", "repeated_cursor", "no_total",
})


class SourceJobs(list[dict]):
    """Postings plus telemetry that does not alter the job dictionaries."""

    def __init__(self) -> None:
        super().__init__()
        self.errors = 0
        self.pages = 0
        self.valid_listings = 0
        self.pagination_stop = ""
        self.query_stops: dict[int, str] = {}  # One-based ordinals, not search terms.
        self.pagination_stops: Counter[str] = Counter()
        self.failure_counts: Counter[str] = Counter()
        self.board_failures: list[BoardFailure] = []
        self.description_kinds: dict[int, DescriptionKind] = {}  # Identity of an appended job.

    def fail(self, reason: str) -> None:
        self.errors += 1
        self.failure_counts[reason] += 1

    def ok(self, response: requests.Response | None) -> TypeGuard[requests.Response]:
        if response is not None and response.status_code == 200:
            return True
        self.fail("transport" if response is None else f"http_{response.status_code}")
        return False

    def json_rows(
        self, response: requests.Response | None, key: str | None = None, *, skip: int = 0,
    ) -> Iterator[dict]:
        if not self.ok(response):
            return
        try:
            data = response.json()
        except (ValueError, RecursionError):
            self.fail("invalid_payload")
            return
        rows = data.get(key) if isinstance(data, dict) and key is not None else data
        if not isinstance(rows, list) or (key is not None and not isinstance(data, dict)):
            self.fail("invalid_payload")
            return
        # A legitimately empty listing is evidence even when another task fails.
        if len(rows) <= skip:
            self.valid_listings += 1
        for row in rows[skip:]:
            if isinstance(row, dict):
                self.valid_listings += 1
                yield row
            else:
                self.fail("invalid_payload")


def _robots_allow_career_page(url: str, host: str, *, timeout: float = 10) -> bool:
    # The canonical HTTPS origin has an exact DNS hostname and port 443.
    robots_url = f"{PROTO}{host}/robots.txt"
    response = safe_get(
        robots_url, headers={"User-Agent": USER_AGENT}, timeout=timeout, max_retries=1,
        host_policy={host}.__contains__, allow_redirects=False,
    )
    if response is None:
        return False
    if response.status_code in (404, 410):
        return True  # Explicitly missing rules, not an unavailable or denied request.
    media_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
    if response.status_code != 200 or media_type not in ("", "text/plain"):
        return False
    parser = RobotFileParser(robots_url)
    try:
        text = response.content.decode("utf-8-sig")
        if text.lstrip().startswith("<"):
            return False  # Do not mistake an HTML error page for an empty policy.
        parser.parse(text.splitlines())
        return parser.can_fetch(USER_AGENT, url)
    except ValueError:
        return False


DISCOVERED_CAREER_SOURCE = "Discovered CareerPage (JSON-LD)"


def fetch_discovered_career_page(url: str) -> SourceJobs:
    out = SourceJobs()
    try:
        url, host, _ = https_target(url, public_company_host)
    except OutboundPolicyError:
        out.fail("invalid_url")
        return out
    if not _robots_allow_career_page(url, host, timeout=4):
        out.fail("robots_disallowed_or_unavailable")
        return out
    response = safe_get(
        url, headers={"User-Agent": USER_AGENT}, timeout=5, max_retries=1,
        host_policy={host}.__contains__, allow_redirects=False,
    )
    if not out.ok(response):
        return out
    try:
        postings = extract_schema_org_jobpostings(response.text, url)
    except (ValueError, RecursionError):
        out.fail("invalid_payload")
        return out
    out.valid_listings = 1
    for posting in postings:
        out.append({
            **posting, "source": DISCOVERED_CAREER_SOURCE, "career_page_url": url,
            "published_dt": _gupy_posted(posting["datePosted"]), "generic_url": posting["url"] == url,
        })
    return out


def _source_text(value, default=""):
    return value if isinstance(value, str) else default


def _source_object(value):
    return value if isinstance(value, dict) else {}


@dataclass
class PostingAssessment:
    job: dict
    company: str
    title: str
    url: str
    location: str
    description: str
    recent: bool
    mandatory: bool
    info: str
    fit: dict | None

    def rank(self) -> tuple:
        return (
            self.recent, self.mandatory, self.fit["fit_percent"] if self.fit is not None else -1,
            len(self.description.strip()),
        )


def assess_unique_postings(
    jobs: Iterable[dict], *, resume_text: str, target_region: str | None, now: datetime,
    seen: Mapping[str, object] | None = None,
) -> tuple[dict[str, PostingAssessment], int, int]:
    """Keep first identity order; replace a copy only when it advances further or has better evidence."""
    selected: dict[str, PostingAssessment] = {}
    suppressed: set[str] = set()
    malformed = duplicates = 0
    for job in jobs:
        company, title, url = (_source_text(job.get(key)).strip() for key in ("company", "title", "url"))
        if not company or not title or not url:
            malformed += 1
            continue
        key = compute_posting_hash(job)
        if key in suppressed:
            continue
        if seen is not None and was_job_seen(seen, company, title, job_hash=key):
            # A historic title can match one copy even when another copy was renamed.
            suppressed.add(key)
            selected.pop(key, None)
            continue
        location, description = (_source_text(job.get(field)) for field in ("location", "description"))
        recent = is_within_max_age(job.get("published_dt"), now=now)
        mandatory, info = (
            passes_mandatory_filters(title, location, description, target_region=target_region, now=now)
            if recent else (False, "")
        )
        previous = selected.get(key)
        if previous is not None:
            duplicates += 1
            if (recent, mandatory, title, description) == (
                previous.recent, previous.mandatory, previous.title, previous.description,
            ):
                continue  # Equal fit inputs and funnel progress; retain the first occurrence.
        fit = evaluate_job_fit(title, description, resume_text=resume_text) if mandatory else None
        candidate = PostingAssessment(job, company, title, url, location, description, recent, mandatory, info, fit)
        if previous is not None and candidate.rank() <= previous.rank():
            continue
        selected[key] = candidate
    return selected, duplicates, malformed


def fetch_greenhouse(comp: str) -> SourceJobs:
    out = SourceJobs()
    r = safe_get(f"{PROTO}{ATS_API_HOSTS['greenhouse']}/v1/boards/{comp}/jobs?content=true", ats="greenhouse")
    for it in out.json_rows(r, "jobs"):
        dt = None
        if updated := it.get("updated_at"):
            try:
                dt = datetime.fromisoformat(_source_text(updated).replace("Z", "+00:00"))
            except ValueError:
                out.fail("invalid_date")
        out.append({
            "source": "Greenhouse", "posting_board": comp.lower(), "posting_id": _posting_id(it.get("id")),
            "company": comp.capitalize(),
            "title": _source_text(it.get("title")),
            "location": _source_text(_source_object(it.get("location")).get("name")),
            "url": _source_text(it.get("absolute_url")),
            "description": clean_description(_source_text(it.get("content"))),
            "published_dt": dt,
        })
    slug = comp.lower()
    if re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", slug):
        out.board_failures.extend({"slug": slug, "status": status} for status in sorted(out.failure_counts))
    return out


def fetch_lever(comp):
    out = SourceJobs()
    r = safe_get(f"{PROTO}{ATS_API_HOSTS['lever']}/v0/postings/{comp}?mode=json", ats="lever")
    for it in out.json_rows(r):
        dt = None
        if ms := it.get("createdAt"):
            try:
                dt = datetime.fromtimestamp(ms / 1000.0, tz=UTC)
            except (TypeError, ValueError, OverflowError, OSError):
                out.errors += 1
        out.append({
            "source": "Lever", "posting_board": comp.lower(), "posting_id": _posting_id(it.get("id")).lower(),
            "company": comp.capitalize(),
            "title": _source_text(it.get("text")),
            "location": _source_text(_source_object(it.get("categories")).get("location")),
            "url": _source_text(it.get("hostedUrl")),
            "description": clean_description(_source_text(it.get("descriptionPlain") or it.get("description"))),
            "published_dt": dt,
        })
    return out


def fetch_ashby(comp):
    out = SourceJobs()
    r = safe_get(f"{PROTO}{ATS_API_HOSTS['ashby']}/posting-api/job-board/{comp}", ats="ashby")
    for it in out.json_rows(r, "jobs"):
        loc = _source_text(it.get("location"))
        out.append({
            "source": "Ashby",
            "company": comp.capitalize(),
            "title": _source_text(it.get("title")),
            "location": f"Remote - {loc}" if it.get("isRemote") is True else loc,
            "url": _source_text(it.get("jobUrl")),
            "description": clean_description(_source_text(it.get("descriptionHtml") or it.get("descriptionPlain"))),
            "published_dt": None,
        })
    return out


_ENTERPRISE_PAGE_CAP = 3
# Keep a fixed request budget per company, independent of the profile size.
_WORKDAY_COMPANY_SEARCH_CAP = 12


def _collect_enterprise_pages(out, fetch_page, make_job, seen, *, row_key, total_key, limit, workday_company=None):
    query_seen: set[str | tuple[str, str]] = set()
    for page in range(_ENTERPRISE_PAGE_CAP):
        offset = page * limit
        try:
            r = fetch_page(offset)
        except (requests.RequestException, OSError) as exc:
            if workday_company is not None:
                logger.warning("[Workday] %s request failed (%s)", workday_company, type(exc).__name__)
            out.fail("transport")
            return "request_error"
        if not out.ok(r):
            if workday_company is not None and r is not None:
                logger.warning("[Workday] %s returned HTTP %d", workday_company, r.status_code)
            return "request_error" if r is None else f"http_{r.status_code}"
        try:
            data = _source_object(r.json())
        except (ValueError, RecursionError):
            data = {}
        rows = data.get(row_key)
        errors_before = out.errors
        previous_count = len(query_seen)
        if not isinstance(rows, list):
            out.fail("invalid_payload")
        else:
            out.pages += 1  # Count valid envelopes, including an empty results page.
            if not rows:
                out.valid_listings += 1
            for row in rows:
                if not isinstance(row, dict):
                    out.fail("invalid_payload")
                    continue
                out.valid_listings += 1
                key, job = make_job(row)
                query_seen.add(key)
                if key not in seen:
                    seen.add(key)
                    out.append(job)
        if errors_before != out.errors:
            if workday_company is not None:
                logger.warning("[Workday] %s returned unexpected posting data", workday_company)
            return "invalid_page"
        if not rows:
            return "empty_page"
        if len(query_seen) == previous_count:
            return "repeated_page"
        total = data.get(total_key)
        if type(total) is not int or total < 0:
            return "no_total"  # Keep the rows, but do not guess whether another page exists.
        if offset + limit >= total:
            return "total_reached"
    return "page_cap"


def fetch_smartrecruiters(comp):
    out = SourceJobs()
    out.pages = 0
    limit = 100
    endpoint = f"{PROTO}{ATS_API_HOSTS['smartrecruiters']}/v1/companies/{comp}/postings"

    def fetch_page(offset):
        return safe_get(f"{endpoint}?limit={limit}&offset={offset}", ats="smartrecruiters")

    def make_job(it):
        lo = _source_object(it.get("location"))
        loc = ("Remote " if lo.get("remote") is True else "") + f"{lo.get('city', '')} {lo.get('country', '')}".strip()
        posting_id = f"{it.get('id', '')}"
        title = _source_text(it.get("name"))
        return posting_id or (title, loc), {
            "source": "SmartRecruiters",
            "company": comp.capitalize(),
            "title": title,
            "location": loc,
            "url": PROTO + ".".join(["jobs", "smartrecruiters", "com"]) + f"/{comp}/{posting_id}",
            "description": f"{it.get('name', '')} {loc}",
            "published_dt": None,
        }

    out.pagination_stop = _collect_enterprise_pages(
        out, fetch_page, make_job, set(), row_key="content", total_key="totalFound", limit=limit,
    )
    return out


def fetch_workday(ep, search_text: str | tuple[str, ...] = ""):
    out = SourceJobs()
    out.pages = 0
    queries = (search_text,) if isinstance(search_text, str) else search_text
    seen: set[str | tuple[str, str]] = set()
    # Report the most significant stop across independent title searches.
    normal_stops = ("", "total_reached", "empty_page", "no_total", "repeated_page", "page_cap")
    stop_priority = {reason: rank for rank, reason in enumerate(normal_stops)}
    stop = "page_cap" if len(queries) > _WORKDAY_COMPANY_SEARCH_CAP else ""
    if stop:
        out.pagination_stops["query_cap"] = 1

    def make_job(it):
        title = _source_text(it.get("title"))
        location = _source_text(it.get("locationsText"))
        path = _source_text(it.get("externalPath"))
        return path or (title, location), {
            "source": "Workday",
            "company": ep["company"],
            "title": title,
            "location": location,
            "url": ep["base"] + path if path else "",
            "description": f"{title} {location}".strip(),
            "published_dt": None,
        }

    limit = 20
    for ordinal, query in enumerate(queries[:_WORKDAY_COMPANY_SEARCH_CAP], 1):
        def fetch_page(offset, search=query[:200]):
            return SESSION.post(
                ep["url"],
                json={"appliedFacets": {}, "limit": limit, "offset": offset, "searchText": search},
                timeout=15,
                host_policy=WORKDAY_HOSTS.__contains__,
                allow_redirects=False,
            )

        reason = _collect_enterprise_pages(
            out, fetch_page, make_job, seen, row_key="jobPostings", total_key="total", limit=limit,
            workday_company=ep["company"],
        )
        out.query_stops[ordinal] = reason
        stop = max(stop, reason, key=lambda value: stop_priority.get(value, len(normal_stops)))
        if reason in {"http_401", "http_403", "http_429", "http_999"}:
            stop = reason
            break
    out.pagination_stop = stop
    return out


_GUPY_PORTAL = ".".join(["portal", "gupy", "io"])
_GUPY_JOB_PATH = re.compile(r"/jobs?/[A-Za-z0-9_=+-]+/?")
_GUPY_ABSOLUTE_LINK = re.compile(r"""(?:^|[\s\"'<>])(?P<url>https://[^\s\"'<>\\]+)""")
_GUPY_PAGES_PER_QUERY = 3
_GUPY_RESULTS_PER_PAGE = 20
_GUPY_DETAIL_LIMIT = 12


def _gupy_job_url(raw: str) -> str:
    try:
        canonical, _, _ = https_target(raw, lambda host: is_ats_host("gupy", host))
    except OutboundPolicyError:
        return ""
    url = urllib.parse.urlsplit(canonical)
    if not _GUPY_JOB_PATH.fullmatch(url.path):
        return ""
    return url._replace(path=url.path.rstrip("/"), query="").geturl()


def _gupy_json(raw: str) -> object:
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        return None


def _gupy_json_objects(payload: object):
    stack = [payload]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            yield item
            stack.extend(reversed(item.values()))
        elif isinstance(item, list):
            stack.extend(reversed(item))


def _gupy_description(raw: str) -> str:
    return _parsed_description(BeautifulSoup(html_lib.unescape(raw), "html.parser"))[:12000] if raw else ""


def _gupy_mode(row: dict) -> str:
    mode = _normalized_text(_source_text(row.get("workplaceType") or row.get("jobLocationType")))
    if mode in {"hybrid", "hibrido"}:
        return "Hybrid"
    if mode in {"on-site", "onsite", "on site", "presencial"} or row.get("isRemoteWork") is False:
        return "On-site"
    if mode in {"remote", "remoto", "telecommute"} or row.get("isRemoteWork") is True:
        return "Remote"
    return ""


def _gupy_region(row: dict) -> str:
    region = clean_html(_source_text(row.get("location")))
    if region:
        return region
    country = row.get("country")
    country = country.get("name") if isinstance(country, dict) else country
    country = _source_text(country)
    if country.upper() == "BR":
        country = "Brazil"
    return ", ".join(dict.fromkeys(filter(None, (
        clean_html(_source_text(row.get("city"))), clean_html(_source_text(row.get("state"))), clean_html(country),
    ))))


def _gupy_posted(raw: str) -> datetime | None:
    if re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:$|T)", raw):
        try:
            return datetime.fromisoformat(raw)
        except ValueError:
            pass
    return None


def _gupy_next_offset(payload: object, page: int, expected_offset: int) -> int | None:
    # The public /vagas SSR payload reports zero-based offsets for the one-based page parameter.
    data = _source_object(payload)
    for key in ("props", "pageProps", "initialJobList", "pagination"):
        data = _source_object(data.get(key))
    total, limit, offset = (data.get(key) for key in ("total", "limit", "offset"))
    if type(total) is not int or type(limit) is not int or type(offset) is not int:
        return None
    if limit <= 0 or offset != expected_offset or offset != (page - 1) * limit:
        return None
    next_offset = offset + limit
    return next_offset if next_offset < total else None


def _gupy_listing(soup: BeautifulSoup, html: str, payload: object):
    for row in _gupy_json_objects(payload):
        url = _gupy_job_url(_source_text(row.get("jobUrl")))
        title = clean_html(_source_text(row.get("name")))
        if url and title:
            yield url, {
                "title": title, "company": clean_html(_source_text(row.get("careerPageName"))),
                "mode": _gupy_mode(row), "region": _gupy_region(row),
                "description": _gupy_description(_source_text(row.get("description"))),
                "published_dt": next((
                    posted for field in ("publishedDate", "publishedAt", "datePosted")
                    if (posted := _gupy_posted(_source_text(row.get(field)))) is not None
                ), None),
            }
    # Recover links even when some SSR cards exist. Validate the entire href, not a matching substring.
    found_anchor = False
    for link in soup.find_all("a", href=True):
        url = _gupy_job_url(str(link["href"]))
        if url:
            found_anchor = True
            yield url, {}
    if not found_anchor:
        for match in _GUPY_ABSOLUTE_LINK.finditer(html):
            url = _gupy_job_url(html_lib.unescape(match["url"]))
            if url:
                yield url, {}


def _gupy_detail(soup: BeautifulSoup, url: str) -> dict:
    detail: dict = {}
    for script in soup.find_all("script", type="application/ld+json"):
        for row in _gupy_json_objects(_gupy_json(script.get_text())):
            kind = row.get("@type")
            if kind != "JobPosting" and not (isinstance(kind, list) and "JobPosting" in kind):
                continue
            if "url" in row and _gupy_job_url(_source_text(row["url"])) != url:
                continue
            org = _source_object(row.get("hiringOrganization"))
            locations = row.get("jobLocation")
            addresses = [_source_object(place.get("address")) for place in (
                locations if isinstance(locations, list) else [locations]
            ) if isinstance(place, dict)]
            requirements = row.get("applicantLocationRequirements")
            areas = requirements if isinstance(requirements, list) else [requirements]
            regions = [clean_html(_source_text(area.get("name"))) for area in areas if isinstance(area, dict)]
            if not any(regions):
                regions = [_gupy_region({
                    "city": addr.get("addressLocality"), "state": addr.get("addressRegion"),
                    "country": addr.get("addressCountry"),
                }) for addr in addresses]
            detail = {
                "title": clean_html(_source_text(row.get("title"))),
                "company": clean_html(_source_text(org.get("name"))),
                "mode": _gupy_mode(row), "region": " / ".join(dict.fromkeys(filter(None, regions))),
                "description": _gupy_description(_source_text(row.get("description"))),
                "published_dt": _gupy_posted(_source_text(row.get("datePosted"))),
            }
            break
        if detail:
            break
    h1 = soup.find("h1")
    if not detail.get("title") and h1:
        detail["title"] = clean_html(h1.get_text(" "))
    if not detail.get("description"):
        # Prefer the posting body; the full visible page is a last-resort legacy fallback.
        body = soup.select_one('[data-testid="job-description"], #job-description, main') or soup
        detail["description"] = _parsed_description(body)[:3000]
    return detail


def fetch_gupy(q: str | tuple[str, ...]) -> SourceJobs:
    out = SourceJobs()
    queries = (q,) if isinstance(q, str) else q
    queries = tuple(dict.fromkeys(term.strip() for term in queries if term.strip()))
    if len(queries) > cfg.GUPY_QUERY_LIMIT:
        out.pagination_stops["query_cap"] += 1
    cards: dict[str, dict] = {}
    for ordinal, term in enumerate(queries[:cfg.GUPY_QUERY_LIMIT], 1):
        seen_in_query: set[str] = set()
        expected_offset = 0
        stop = "page_cap"
        for page in range(1, _GUPY_PAGES_PER_QUERY + 1):
            params = {"searchTerm": term, "workplaceType": "remote"}
            if page > 1:
                params["page"] = str(page)
            query = urllib.parse.urlencode(params)
            r = safe_get(
                f"{PROTO}{_GUPY_PORTAL}/vagas?{query}", headers={"Accept": "text/html"}, ats="gupy", same_origin=True,
            )
            if not out.ok(r):
                stop = "request_error" if r is None else f"http_{r.status_code}"
                break
            out.pages += 1
            out.valid_listings += 1
            html = r.text
            soup = BeautifulSoup(html, "html.parser")
            script = soup.find("script", id="__NEXT_DATA__")
            payload = _gupy_json(script.get_text()) if script is not None else None
            seen_on_page: set[str] = set()
            for url, data in _gupy_listing(soup, html, payload):
                if url not in seen_on_page and len(seen_on_page) >= _GUPY_RESULTS_PER_PAGE:
                    out.pagination_stops["result_cap"] += 1
                    break
                seen_on_page.add(url)
                card = cards.setdefault(url, {})
                for key, value in data.items():
                    if value and not card.get(key):
                        card[key] = value
            # Compare within this query: overlapping queries can find different jobs on later pages.
            if seen_on_page <= seen_in_query:
                stop = "repeated_page" if seen_on_page else "empty_page"
                break
            seen_in_query.update(seen_on_page)
            next_offset = _gupy_next_offset(payload, page, expected_offset)
            if next_offset is None:
                stop = "no_continuation"
                break
            expected_offset = next_offset
        out.query_stops[ordinal] = stop
    # Keep the single-query stop unchanged and prefer an incomplete stop for the legacy log.
    out.pagination_stop = max(out.query_stops.values(), default="", key=lambda reason: (
        reason.startswith("http_") or reason == "request_error", reason in _INCOMPLETE_STOPS,
    ))

    detail_attempts = 0
    for url, card in cards.items():
        if not card.get("description") or not card.get("title"):
            if detail_attempts < _GUPY_DETAIL_LIMIT:
                detail_attempts += 1
                r = safe_get(url, timeout=10, ats="gupy", same_origin=True)
                if out.ok(r):
                    detail = _gupy_detail(BeautifulSoup(r.text, "html.parser"), url)
                    for key, value in detail.items():
                        if value and (not card.get(key) or (key == "mode" and value in {"Hybrid", "On-site"})):
                            card[key] = value
            else:
                out.pagination_stops["detail_cap"] = 1
        if not card.get("title"):
            continue
        mode, region = card.get("mode", ""), card.get("region", "")
        out.append({
            "source": "Gupy", "title": card["title"], "url": url,
            "company": card.get("company") or urllib.parse.urlsplit(url).netloc.split(".")[0].capitalize(),
            "location": " - ".join(filter(None, (mode, region))),
            "description": card.get("description", ""), "published_dt": card.get("published_dt"),
        })
    return out


def fetch_remoteok():
    out = SourceJobs()
    r = safe_get(f"{PROTO}{ATS_API_HOSTS['remoteok']}/api", ats="remoteok")
    for it in out.json_rows(r, skip=1):
        smin = it.get("salary_min") or ""
        out.append({
            "source": "RemoteOK", "posting_id": _posting_id(it.get("id")),
            "company": _source_text(it.get("company")),
            "title": _source_text(it.get("position")),
            "location": _source_text(it.get("location"), "Worldwide"),
            "url": _source_text(it.get("url")),
            "description": (f"${smin}/year\n" if smin else "") + clean_description(_source_text(it.get("description"))),
            "published_dt": None,
        })
    return out


def fetch_weworkremotely() -> SourceJobs:
    from email.utils import parsedate_to_datetime
    from xml.etree import ElementTree  # nosec B405

    class RSSBuilder(ElementTree.TreeBuilder):
        def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
            raise ElementTree.ParseError("RSS must not contain a DTD")

    out = SourceJobs()
    host = ATS_API_HOSTS["weworkremotely"]
    by_url: dict[str, dict] = {}
    # Use the aggregate programming feed, not its overlapping subcategories.
    # https://weworkremotely.com/remote-job-rss-feed
    for category in ("customer-support", "devops-sysadmin", "programming"):
        r = safe_get(
            f"{PROTO}{host}/categories/remote-{category}-jobs.rss",
            ats="weworkremotely", same_origin=True, max_retries=1,
        )
        if not out.ok(r):
            continue
        try:
            # The guarded transport bounds the response body; reject DTDs before processing items.
            parser = ElementTree.XMLParser(target=RSSBuilder())  # noqa: S314  # nosec B314
            root = ElementTree.fromstring(r.content, parser=parser)  # noqa: S314  # nosec B314
        except (ElementTree.ParseError, LookupError, ValueError):
            out.fail("invalid_payload")
            continue
        channel = root.find("channel") if root.tag == "rss" else None
        if channel is None:
            out.fail("invalid_payload")
            continue
        if channel.find("item") is None:
            out.valid_listings += 1
        for ordinal, item in enumerate(channel.iterfind("item")):
            if ordinal == 25:
                out.pagination_stops["result_cap"] += 1
                break
            raw_title = item.findtext("title", "").strip()
            company, sep, title = raw_title.partition(":")
            title = title.strip() if sep else raw_title
            if not title:
                out.fail("invalid_payload")
                continue
            try:
                url, _, _ = https_target(item.findtext("link", "").strip(), host.__eq__)
            except OutboundPolicyError:
                out.fail("invalid_payload")
                continue
            out.valid_listings += 1
            # WWR posting paths identify jobs independently of the feed's tracking query.
            path = urllib.parse.urlsplit(url).path
            key = path.rstrip("/") if path.startswith("/remote-jobs/") else url
            published = None
            if raw_date := item.findtext("pubDate", "").strip():
                try:
                    published = parsedate_to_datetime(raw_date)
                except (ValueError, OverflowError):
                    out.fail("invalid_date")
            region = item.findtext("region", "").strip()
            description = _parsed_description(BeautifulSoup(item.findtext("description", ""), "html.parser"))
            if key in by_url:
                job = by_url[key]
                # Fill missing fields but do not replace an explicit region with another one.
                if region and job["location"] == "Remote - Unspecified":
                    job["location"] = region
                if not job["description"]:
                    job["description"] = description
                if job["published_dt"] is None:
                    job["published_dt"] = published
                continue
            job = {
                "source": "WeWorkRemotely",
                "company": (company.strip() if sep else "") or "WWR",
                "title": title,
                "location": region or "Remote - Unspecified",
                "url": url,
                "description": description,
                "published_dt": published,
            }
            by_url[key] = job
            out.append(job)
    return out


_REMOTE_FEED_PAGE_CAP = 3
_HIMALAYAS_PAGE_CAP = 5
_REMOTE_FEED_CURSOR_LIMIT = 2048


def _collect_remote_feed(
    provider, path, query, page_size, parse_job, *, page_cap: int = _REMOTE_FEED_PAGE_CAP,
) -> SourceJobs:
    out = SourceJobs()
    out.pages = 0  # Count valid page envelopes, even if a page is empty.
    out.pagination_stop = "page_cap"
    seen_cursors: set[str] = set()
    seen_jobs: set[tuple[str, str]] = set()
    for _ in range(page_cap):
        url = f"{PROTO}{ATS_API_HOSTS[provider]}{path}?{urllib.parse.urlencode(query)}"
        r = safe_get(url, ats=provider, allow_redirects=False, max_retries=1)
        if not out.ok(r):
            out.pagination_stop = "request_error" if r is None else f"http_{r.status_code}"
            break
        try:
            data = r.json()
        except (ValueError, RecursionError):
            data = None
        rows = data.get("jobs") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            out.errors += 1
            out.pagination_stop = "invalid_page"
            break
        out.pages += 1
        if not rows:
            out.valid_listings += 1
            out.pagination_stop = "empty_page"
            break

        if len(rows) > page_size:
            out.pagination_stops["result_cap"] += 1
        previous_count = len(out)
        valid_rows = False
        for row in rows[:page_size]:
            parsed = parse_job(row, out) if isinstance(row, dict) else None
            if parsed is None:
                out.errors += 1
                continue
            valid_rows = True
            identity, job = parsed
            if identity not in seen_jobs:
                seen_jobs.add(identity)
                out.append(job)
        if not valid_rows:
            out.pagination_stop = "invalid_page"
            break

        cursor = data.get("nextCursor")
        if cursor is None or cursor == "":
            out.pagination_stop = "no_cursor"
            break
        if (not isinstance(cursor, str) or not cursor.strip() or not cursor.isprintable()
                or len(cursor) > _REMOTE_FEED_CURSOR_LIMIT):
            out.errors += 1
            out.pagination_stop = "invalid_cursor"
            break
        if cursor in seen_cursors:
            out.pagination_stop = "repeated_cursor"
            break
        if len(out) == previous_count:
            out.pagination_stop = "repeated_page"
            break
        seen_cursors.add(cursor)
        query["cursor"] = cursor
    return out


def _jobicy_posting(row, out):
    title = _source_text(row.get("jobTitle")).strip()
    url = _source_text(row.get("url")).strip()
    geo = row.get("jobGeo")
    if not title or not url or (geo is not None and not isinstance(geo, str)):
        return None
    job_id = row.get("id")
    slug = _source_text(row.get("jobSlug")).strip()
    identity = ("id", str(job_id)) if type(job_id) is int and job_id > 0 else (
        ("slug", slug) if slug else ("url", url)
    )
    published = None
    if (raw_date := row.get("pubDate")) is not None:
        try:
            published = datetime.fromisoformat(_source_text(raw_date))
        except ValueError:
            out.errors += 1
    return identity, {
        "source": "Jobicy LATAM", "posting_id": identity[1] if identity[0] == "id" else "",
        "company": _source_text(row.get("companyName")),
        "title": title,
        "location": f"Remote - {_source_text(geo).strip() or 'Unspecified'}",
        "url": url,
        "description": clean_description(_source_text(row.get("jobDescription"))
                                         or _source_text(row.get("jobExcerpt"))),
        "published_dt": published,
    }


def fetch_jobicy() -> SourceJobs:
    # https://jobi.cy/apidocs: public cursor pagination retains all original filters.
    count = 50
    return _collect_remote_feed("jobicy", "/api/jobs", {"count": count, "geo": "latam"}, count, _jobicy_posting)


def fetch_remotive():
    out = SourceJobs()
    for cat in ("customer-support", "devops-sysadmin", "software-dev"):
        r = safe_get(f"{PROTO}{ATS_API_HOSTS['remotive']}/api/remote-jobs?category={cat}&limit=40", ats="remotive")
        for it in out.json_rows(r, "jobs"):
            salary = _source_text(it.get("salary"))
            out.append({
                "source": "Remotive (USD)", "posting_id": _posting_id(it.get("id")),
                "company": _source_text(it.get("company_name"), "Remotive"),
                "title": _source_text(it.get("title")),
                "location": _source_text(it.get("candidate_required_location")) or "Worldwide",
                "url": _source_text(it.get("url")),
                "description": f"{salary}\n{clean_description(_source_text(it.get('description')))}",
                "published_dt": None,
            })
    return out


def _himalayas_posting(row, out):
    title = _source_text(row.get("title")).strip()
    guid = _source_text(row.get("guid")).strip()
    url = _source_text(row.get("applicationLink")).strip() or guid
    locs = row.get("locationRestrictions")
    if not title or not url:
        return None
    if locs is not None and (not isinstance(locs, list) or not all(isinstance(s, str) and s.strip() for s in locs)):
        return None  # Do not infer Worldwide from an unreadable restriction.
    published = None
    if (raw_date := row.get("pubDate")) is not None:
        try:
            if type(raw_date) is not int:
                raise ValueError("Expected a Unix timestamp in seconds")
            published = datetime.fromtimestamp(raw_date, tz=UTC)
        except (ValueError, OverflowError, OSError):
            out.errors += 1
    return ("guid", guid) if guid else ("url", url), {
        "source": "Himalayas (USD)", "posting_id": guid,
        "company": _source_text(row.get("companyName"), "Himalayas"),
        "title": title,
        "location": f"Remote - {', '.join(locs) if locs else 'Worldwide'}",
        "url": url,
        "description": clean_description(_source_text(row.get("description")) or _source_text(row.get("excerpt"))),
        "published_dt": published,
    }


def fetch_himalayas() -> SourceJobs:
    limit = 20
    return _collect_remote_feed(
        "himalayas", "/jobs/api", {"limit": limit}, limit, _himalayas_posting, page_cap=_HIMALAYAS_PAGE_CAP,
    )


_LINKEDIN_BATCH_LIMIT = 2
_LINKEDIN_TERMS_PER_BATCH = 4
_LINKEDIN_PAGE_SIZE = 25
_LINKEDIN_DETAIL_LIMIT = 6
_LINKEDIN_VIEW_PATH = re.compile(r"/(?:comm/)?jobs/view/(?:[A-Za-z0-9._~%-]+-)?([0-9]{1,20})/?")


def _linkedin_queries() -> tuple[str, ...]:
    # Keep the existing first query; at most one more batch uses profile terms it missed.
    queries = list(dict.fromkeys(q for q in cfg.LINKEDIN_BOOLEAN_QUERIES if q.strip()))[:_LINKEDIN_BATCH_LIMIT]
    if len(queries) == 1:
        terms = cfg.TITLE_KEYWORDS
        already_queried = {" ".join(term.split()).casefold() for term in terms[:_LINKEDIN_TERMS_PER_BATCH]}
        extra = [
            term for term in workday_search_terms(terms[_LINKEDIN_TERMS_PER_BATCH:])
            if term.casefold() not in already_queried and '"' not in term
        ][:_LINKEDIN_TERMS_PER_BATCH]
        if extra:
            queries.append(" OR ".join(f'"{term}"' for term in extra))
    return tuple(queries)


def _linkedin_publication_date(raw: str) -> datetime | None:
    # Only use a machine-readable timestamp on the card, not relative display text.
    if not re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:$|T)", raw):
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def fetch_linkedin(
    q: str | tuple[str, ...],
    loc: str,
    *,
    max_seconds: float = 90.0,
    max_details: int = _LINKEDIN_DETAIL_LIMIT,
) -> SourceJobs:
    out = SourceJobs()
    deadline = time.monotonic() + max_seconds
    origin = f"{PROTO}{ATS_API_HOSTS['linkedin']}"
    guest = f"{origin}/jobs-guest/jobs/api"
    queries = (q,) if isinstance(q, str) else q[:_LINKEDIN_BATCH_LIMIT]
    if not isinstance(q, str) and len(q) > _LINKEDIN_BATCH_LIMIT:
        out.pagination_stops["query_cap"] = 1
    cards: dict[str, dict] = {}
    for keywords in queries:
        if time.monotonic() >= deadline:
            out.pagination_stops["time_cap"] = 1
            break
        for start in (0, _LINKEDIN_PAGE_SIZE):
            if time.monotonic() >= deadline:
                out.pagination_stops["time_cap"] = 1
                break
            query = urllib.parse.urlencode({
                "keywords": keywords, "location": loc, "f_WT": "2", "f_TPR": "r2592000", "start": start,
            })
            r = safe_get(
                f"{guest}/seeMoreJobPostings/search?{query}", ats="linkedin", allow_redirects=False, max_retries=1,
                return_rate_limit_response=True,
            )
            if r is not None and r.status_code == 204:
                out.valid_listings += 1
                out.pagination_stops["empty_page"] += 1
                break  # No more results for this query.
            if not out.ok(r):
                stop = "request_error" if r is None else f"http_{r.status_code}"
                out.pagination_stops[stop] += 1
                return out  # Preserve earlier cards; do not make more requests on a failed listing.
            listing = BeautifulSoup(r.text, "html.parser")
            listing_cards = listing.select("li:has(.base-search-card__title)", limit=_LINKEDIN_PAGE_SIZE)
            if not listing_cards:
                if r.text.strip():
                    # A nonempty unexpected document may be a login or access challenge.
                    out.fail("invalid_payload")
                    out.pagination_stops["invalid_page"] += 1
                    return out
                out.valid_listings += 1
                out.pagination_stops["empty_page"] += 1
                break
            out.valid_listings += 1
            out.pages += 1
            if start == _LINKEDIN_PAGE_SIZE:
                out.pagination_stops["page_cap"] += 1
            for card in listing_cards:
                title_node = card.select_one(".base-search-card__title")
                company_node = card.select_one(".base-search-card__subtitle")
                link_node = card.select_one("a.base-card__full-link[href], a[href*='/jobs/view/']")
                if not title_node or not company_node or not link_node:
                    continue
                title = title_node.get_text(" ", strip=True)
                company = company_node.get_text(" ", strip=True)
                href = str(link_node.get("href", ""))
                try:
                    canonical, _, _ = https_target(
                        origin + href if href.startswith(("/jobs/view/", "/comm/jobs/view/")) else href,
                        lambda host: is_ats_host("linkedin", host),
                    )
                except OutboundPolicyError:
                    continue
                match = _LINKEDIN_VIEW_PATH.fullmatch(urllib.parse.urlsplit(canonical).path)
                if not title or not company or not match:
                    continue
                job_id = match[1]
                date_node = card.select_one("time[datetime]")
                published = _linkedin_publication_date(str(date_node.get("datetime", ""))) if date_node else None
                if job_id in cards:
                    if cards[job_id]["published_dt"] is None:
                        cards[job_id]["published_dt"] = published
                    continue
                location_node = card.select_one(".job-search-card__location")
                card_location = location_node.get_text(" ", strip=True) if location_node else ""
                location = f"Remote - {card_location or loc}"
                cards[job_id] = job = {
                    "source": "LinkedIn",
                    "company": company,
                    "title": title,
                    "location": location,
                    "url": f"{origin}/jobs/view/{job_id}",
                    "description": f"{title} {company} {location}",
                    "published_dt": published,
                }
                out.append(job)
                out.description_kinds[id(job)] = "title_location_only"

    detail_attempts = 0
    for job_id, job in cards.items():
        if time.monotonic() >= deadline:
            out.pagination_stops["time_cap"] = 1
            break
        if detail_attempts >= max_details:
            out.pagination_stops["detail_cap"] = 1
            break
        title_reason = cfg.title_rejection_reason(_source_text(job["title"]))
        if title_reason is not None or not is_within_max_age(job["published_dt"]):
            continue
        detail_attempts += 1
        r = safe_get(
            f"{guest}/jobPosting/{job_id}", timeout=10, ats="linkedin", allow_redirects=False, max_retries=1,
            return_rate_limit_response=True,
        )
        if not out.ok(r):
            # Only a missing or expired job is local to this detail. Rate limits,
            # redirects, access denials and other failures end the LinkedIn task.
            if r is None or r.status_code not in (404, 410):
                break
            continue
        detail = BeautifulSoup(r.text, "html.parser")
        description_node = detail.select_one(".show-more-less-html__markup")
        if description_node is None:
            out.fail("invalid_payload")
            break  # An unexpected page could be an access challenge.
        description = _parsed_description(description_node)
        if description:
            job["description"] = description
            out.description_kinds.pop(id(job), None)
    return out


TELEGRAM_TEXT_LIMIT = 4096


def _telegram_post(token, chat_id, text, *, parse_mode=None):
    payload = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    try:
        response = SESSION.post(
            f"{PROTO}api.telegram.org/bot{token}/sendMessage", json=payload, timeout=15,
        )
        if response.status_code == 200:
            data = response.json()
            if isinstance(data, dict) and data.get("ok") is True:
                return True
        logger.warning("[TELEGRAM] Message was not accepted")
    except (requests.RequestException, OSError, ValueError, RecursionError) as exc:
        logger.warning("[TELEGRAM] Delivery failed (%s)", type(exc).__name__)
    return False


def _telegram_chunks(text):
    """Split plain text on character boundaries within Telegram's UTF-16 limit."""
    start = units = 0
    for index, character in enumerate(text):
        size = 2 if ord(character) > 0xFFFF else 1
        if units + size > TELEGRAM_TEXT_LIMIT:
            yield text[start:index]
            start, units = index, 0
        units += size
    if text:
        yield text[start:]


def _send_telegram_text(token, chat_id, text):
    return all(_telegram_post(token, chat_id, part) for part in _telegram_chunks(text))


def send_email_digest(subject: str, body: str) -> bool:
    import smtplib
    from email.message import EmailMessage

    u, p = os.environ.get("GMAIL_USER", ""), os.environ.get("GMAIL_APP_PASSWORD", "")
    if not (u and p):
        return False
    try:
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = subject, u, u
        msg.set_content(body)
        with smtplib.SMTP_SSL(".".join(["smtp", "gmail", "com"]), 465, timeout=15) as s:
            s.login(u, p)
            s.send_message(msg)
        return True
    except Exception as e:
        logger.error(f"Email error: {type(e).__name__}")
        return False


def workday_search_terms(role_titles: Iterable[str]) -> tuple[str, ...]:
    """Return distinct, nonempty role phrases for separate Workday searches."""
    terms: dict[str, str] = {}
    for role in role_titles:
        cleaned = " ".join(role.split())
        if cleaned:
            terms.setdefault(cleaned.casefold(), cleaned)
    return tuple(terms.values())


def referral_count(company: str) -> int:
    """Count connections for a company name matched as a whole phrase."""
    name = _normalized_text(company)
    return sum(
        count for company_name, count in cfg.NETWORK_CONNECTIONS.items()
        if _has_phrase(name, (candidate := _normalized_text(company_name))) or _has_phrase(candidate, name)
    ) if name else 0


def _matching_connection_names(company: str, value: object) -> list[str]:
    if not isinstance(value, dict):
        return []
    name = _normalized_text(company)
    if not name:
        return []
    contacts: dict[str, None] = {}
    for company_name, names in value.items():
        if not isinstance(company_name, str):
            continue
        candidate = _normalized_text(company_name)
        if candidate and (_has_phrase(name, candidate) or _has_phrase(candidate, name)):
            contacts.update(dict.fromkeys(clean_connection_names(names)))
            if len(contacts) >= 10:
                break
    return list(contacts)[:10]


def _referral_label(
    company: str, locale: str, connection_names: object, *, names_only: bool = False,
) -> str:
    names = _matching_connection_names(company, connection_names)
    count = max(referral_count(company), len(names))
    if not count or (names_only and not names):
        return ""
    labels = JOB_ALERT_LABELS.get(locale, JOB_ALERT_LABELS["en-US"])
    label = labels["referrals"].format(count=count)
    return f"{label} ({', '.join(names)})" if names else label


def job_rank_key(fit_percent: float, company: str) -> tuple[float, int]:
    """Rank highest fit first, with referrals only breaking exact ties."""
    return fit_percent, referral_count(company)


def company_disclosure(company: str) -> Literal["disclosed", "undisclosed_staffing"]:
    name = " ".join(company.lower().split())
    name = re.sub(r",? (?:inc|llc|ltd|corp|ltda)\.?$", "", name)
    if name in {"", "toptal", "crossover", "crossover for work", "wwr", "remotive", "himalayas",
                "confidential", "undisclosed", "unknown", "confidencial"}:
        return "undisclosed_staffing"
    return "disclosed"


def company_search_url(company: str) -> str | None:
    """Build a safe fixed-origin external search link for disclosed companies without a verified Glassdoor profile."""
    cleaned = " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f<>\"']", " ", company).split())[:120].strip()
    if not cleaned or company_disclosure(cleaned) != "disclosed":
        return None
    query = urllib.parse.quote_plus(f"{cleaned} company reviews")
    return f"{PROTO}www.google.com/search?q={query}"


def send_telegram(
    token: str, chat_id: str, job: Mapping[str, object], fit: Mapping[str, Any], sal: str, tz: object, *,
    locale: str = "en-US", connection_names: object = None,
) -> bool:
    c, t, u = (_source_text(job.get(key)).strip() for key in ("company", "title", "url"))
    if not u.startswith(PROTO):
        return False
    labels = JOB_ALERT_LABELS.get(locale, JOB_ALERT_LABELS["en-US"])
    skills = ", ".join(fit["top_ats"]) or labels["none"]
    gaps = ", ".join(fit["missing"]) or labels["none"]
    referral = _referral_label(c, locale, connection_names)
    referral_line = f"{html_lib.escape(referral)}\n" if referral else ""
    heading = html_lib.escape(labels["heading"].format(score=fit["fit_percent"]))
    fields = (
        ("company", c), ("role", t), ("location", f"{job['location']} ({job['source']})"),
        ("salary", sal), ("skills", skills), ("gaps", gaps),
    )
    body = "\n".join(f"<b>{labels[key]}:</b> {html_lib.escape(value)}" for key, value in fields)
    msg = f"<b>{heading}</b>\n{body}\n\n{referral_line}<a href='{html_lib.escape(u)}'>{labels['apply']}</a>"
    if len(msg.encode("utf-16-le")) // 2 > TELEGRAM_TEXT_LIMIT:
        # Preserve the job message cap. Oversized records go to the run digest.
        return False
    context = html_lib.escape(labels[company_disclosure(c)])
    extended = f"{msg}\n{context}"
    if len(extended.encode("utf-16-le")) // 2 <= TELEGRAM_TEXT_LIMIT:
        msg = extended
    if (reviews := resolve_glassdoor_url(c)) is not None:
        extended = f"{msg}\n<a href='{html_lib.escape(reviews)}'>{html_lib.escape(labels['glassdoor'])}</a>"
        if len(extended.encode("utf-16-le")) // 2 <= TELEGRAM_TEXT_LIMIT:
            msg = extended
    elif (search := company_search_url(c)) is not None:
        extended = f"{msg}\n<a href='{html_lib.escape(search)}'>{html_lib.escape(labels['company_search'])}</a>"
        if len(extended.encode("utf-16-le")) // 2 <= TELEGRAM_TEXT_LIMIT:
            msg = extended
    return _telegram_post(token, chat_id, msg, parse_mode="HTML")


def build_upskilling_summary(evaluated_jobs: list) -> str:
    if not evaluated_jobs:
        return ""
    gap_counts: Counter[str] = Counter()
    for item in evaluated_jobs:
        for m in item.get("missing", []):
            gap_counts[m.upper()] += 1
    top5 = gap_counts.most_common(5)
    if not top5:
        return ""
    tot = len(evaluated_jobs)
    lines = [f"SCIENTIFIC UPSKILLING RADAR (across {tot} target roles):"]
    for i, (sk, cnt) in enumerate(top5, 1):
        lines.append(f"{i}. {sk} — missing in {round((cnt / tot) * 100, 1)}% of roles")
    return "\n".join(lines)


def active_discovered_urls(now: datetime) -> Iterator[str]:
    remaining = max(0, MAX_ACTIVE_COMPANIES - len({
        company_key(slug) for boards in cfg.ATS_BOARDS.values() for slug in boards
    }))
    for page in load_career_pages():
        if remaining and not is_paused(page, now):
            yield page["careers_url"]
            remaining -= 1


def iter_source_tasks(
    prof: Mapping[str, object],
) -> Iterator[tuple[str, Callable[..., SourceJobs], tuple[object, ...]]]:
    """Yield the configured (source label, fetcher, positional arguments) tasks."""
    for key, label, fetch in (
        ("greenhouse", "Greenhouse", fetch_greenhouse),
        ("lever", "Lever", fetch_lever),
        ("ashby", "Ashby", fetch_ashby),
    ):
        for company in cfg.ATS_BOARDS.get(key, []):
            yield label, fetch, (company,)
    now = datetime.now(UTC)
    for career_url in active_discovered_urls(now):
        yield DISCOVERED_CAREER_SOURCE, fetch_discovered_career_page, (career_url,)
    workday_terms = workday_search_terms(cfg.TITLE_KEYWORDS)
    if workday_terms:
        for endpoint in cfg.WORKDAY_ENDPOINTS:
            yield "Workday", fetch_workday, (endpoint, workday_terms)
    for label, fetch, inputs in (
        ("SmartRecruiters", fetch_smartrecruiters, cfg.SMARTRECRUITERS_COMPANIES),
    ):
        for value in inputs:
            yield label, fetch, (value,)
    if cfg.GUPY_SHORT_QUERIES:
        yield "Gupy", fetch_gupy, (tuple(cfg.GUPY_SHORT_QUERIES),)
    yield "RemoteOK", fetch_remoteok, ()
    yield "WeWorkRemotely", fetch_weworkremotely, ()
    yield "Jobicy LATAM", fetch_jobicy, ()
    yield "Remotive (USD)", fetch_remotive, ()
    yield "Himalayas (USD)", fetch_himalayas, ()
    linkedin_queries = _linkedin_queries()
    if linkedin_queries:
        # One task shares the detail budget and stops all job queries on an access block.
        linkedin_query = linkedin_queries[0] if len(linkedin_queries) == 1 else linkedin_queries
        yield "LinkedIn", fetch_linkedin, (linkedin_query, prof.get("target_region") or "Brazil")


class SourceHealth(TypedDict):
    jobs: int
    errors: int
    collection_status: Literal["complete", "partial", "unavailable"]
    description_counts: dict[str, int]
    failure_counts: dict[str, int]
    pagination_stops: dict[str, int]
    board_failures: NotRequired[list[BoardFailure]]


def _tally(counts: dict[str, int], reason: str, amount: int = 1) -> None:
    if amount > 0:
        counts[reason] = counts.get(reason, 0) + amount


def collect_sources(
    prof: Mapping[str, object],
    *,
    tasks: Iterable[tuple[str, Any, tuple[Any, ...]]] | None = None,
    max_seconds: float | None = None,
) -> tuple[list[dict], dict[str, SourceHealth]]:
    """Collect postings and report coverage independently of matching and alerts."""
    raw_jobs: list[dict] = []
    health: dict[str, SourceHealth] = {}
    available: set[str] = set()
    deadline = (time.monotonic() + max_seconds) if max_seconds is not None else None
    task_items = list(iter_source_tasks(prof)) if tasks is None else list(tasks)
    pool = ThreadPoolExecutor(max_workers=cfg.MAX_WORKERS)
    budget_exceeded = False
    try:
        futures = {}
        for label, fetch, args in task_items:
            health.setdefault(label, {
                "jobs": 0, "errors": 0, "collection_status": "complete",
                "description_counts": {"description": 0, "title_location_only": 0, "missing": 0},
                "failure_counts": {}, "pagination_stops": {},
            })
            futures[pool.submit(fetch, *args)] = label
        remaining_timeout = max(0.1, deadline - time.monotonic()) if deadline is not None else None
        try:
            for future in as_completed(futures, timeout=remaining_timeout):
                label = futures[future]
                metrics = health[label]
                try:
                    jobs = future.result()
                    if not isinstance(jobs, list):
                        raise TypeError("Unexpected source result")
                except Exception as exc:
                    logger.warning("[SOURCE] %s failed (%s)", label, type(exc).__name__)
                    metrics["errors"] += 1
                    _tally(metrics["failure_counts"], "task_error")
                    continue
                valid = [j for j in jobs if isinstance(j, dict)]
                errors = len(jobs) - len(valid)
                _tally(metrics["failure_counts"], "invalid_payload", errors)
                if valid or (not isinstance(jobs, SourceJobs) and not errors):
                    available.add(label)
                if isinstance(jobs, SourceJobs):
                    if jobs.valid_listings:
                        available.add(label)
                    errors += jobs.errors
                    for reason, count in jobs.failure_counts.items():
                        _tally(metrics["failure_counts"], reason, count)
                    _tally(metrics["failure_counts"], "unknown", jobs.errors - sum(jobs.failure_counts.values()))
                    stops = jobs.pagination_stops.copy()
                    if jobs.query_stops:
                        stops.update(jobs.query_stops.values())
                    elif jobs.pagination_stop and not stops[jobs.pagination_stop]:
                        stops[jobs.pagination_stop] = 1
                    for reason, count in stops.items():
                        _tally(metrics["pagination_stops"], reason, count)
                    if jobs.board_failures:
                        metrics["board_failures"] = sorted(
                            metrics.get("board_failures", []) + jobs.board_failures,
                            key=lambda item: (item["slug"], item["status"]),
                        )[:_BOARD_FAILURE_LIMIT]
                    if stops:
                        logger.info("[SOURCE] %s: %d listing pages, %d postings, stops: %s",
                                    label, jobs.pages, len(valid), dict(sorted(stops.items())))
                for job in valid:
                    kind: DescriptionKind = "missing"
                    if _source_text(job.get("description")).strip():
                        if job.get("source") in ("Workday", "SmartRecruiters"):
                            kind = "title_location_only"
                        else:
                            kind = (
                                jobs.description_kinds.get(id(job), "description")
                                if isinstance(jobs, SourceJobs)
                                else "description"
                            )
                    metrics["description_counts"][kind] += 1
                if errors:
                    logger.warning("[SOURCE] %s encountered %d errors", label, errors)
                metrics["errors"] += errors
                metrics["jobs"] += len(valid)
                raw_jobs.extend(valid)
                if deadline is not None and time.monotonic() >= deadline:
                    budget_exceeded = True
                    break
        except TimeoutError:
            budget_exceeded = True
        if budget_exceeded:
            for fut, label in futures.items():
                if not fut.done():
                    fut.cancel()
                    _tally(health[label]["pagination_stops"], "time_cap")
            logger.warning("[SOURCE] Collection reached max_seconds budget (%.0fs)", max_seconds or 0.0)
    finally:
        pool.shutdown(wait=not budget_exceeded, cancel_futures=budget_exceeded)
    for label, metrics in health.items():
        if _INCOMPLETE_STOPS.intersection(metrics["pagination_stops"]):
            metrics["collection_status"] = "partial"
        elif metrics["errors"]:
            metrics["collection_status"] = "partial" if label in available else "unavailable"
    return raw_jobs, health


def _update_source_health(seen, health):
    previous = seen.get(SOURCE_HEALTH, {})
    current = {}
    for label, metrics in health.items():
        prior = previous.get(label, {})
        empty = metrics["jobs"] == 0
        current[label] = {
            # Keep the persisted alert-state schema independent of audit telemetry.
            "jobs": metrics["jobs"],
            "errors": metrics["errors"],
            "zero_runs": prior.get("zero_runs", 0) + 1 if empty else 0,
            "warned": prior.get("warned", False) if empty else False,
        }
    seen[SOURCE_HEALTH] = current
    return current


def _append_step_summary(text):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return False
    try:
        # GitHub uploads at most 1 MiB per step. Do not promise an oversized digest.
        with open(path, "a+b") as summary:
            data = text.encode("utf-8")
            if summary.tell() + len(data) > 1024 * 1024:
                return False
            summary.write(data)
        return True
    except (OSError, ValueError) as exc:
        logger.warning("[SUMMARY] Could not write scan summary (%s)", type(exc).__name__)
        return False


_REJECTION_CODES = {
    "Outside target role scope": "role_scope",
    "Missing domain technical anchors": "technical_anchors",
    "Blocked location": "blocked_location",
    "Visa/citizenship restriction": "visa",
    "Hybrid / on-site model": "hybrid",
    "No explicit remote indicator": "remote_indicator",
    "Outside allowed remote regions": "remote_region",
    "Outside availability window": "availability",
}


def _top_diagnostic_rows(counts: Counter[str]) -> list[DiagnosticRow]:
    return [{"label": label, "count": count}
            for label, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:5]]


def _collect_scan_counters(
    fetched: int,
    postings: Mapping[str, PostingAssessment],
) -> tuple[ScanFunnel, Counter[str], Counter[str], Counter[str]]:
    aliases = cfg.skill_alias_index()
    skills = {cfg.canonical_skill(skill, aliases) for skill in cfg.SKILL_WEIGHTS}
    patterns = {skill: _skill_patterns(skill, aliases) for skill in skills if is_diagnostic_skill(skill)}
    rejections: Counter[str] = Counter()
    demand: Counter[str] = Counter()
    gaps: Counter[str] = Counter()
    passed_age = passed_mandatory = met_threshold = 0
    for posting in postings.values():
        if not posting.recent:
            continue
        passed_age += 1
        title_reason = cfg.title_rejection_reason(posting.title)
        if title_reason is None:
            required, preferred = _job_skill_sections(posting.title, posting.description)
            demand.update(
                skill
                for skill, expressions in patterns.items()
                if any(expr.search(required) or expr.search(preferred) for expr in expressions)
            )
        fit = posting.fit
        if not posting.mandatory:
            reason = _REJECTION_CODES.get(posting.info.partition(":")[0])
            rejections[reason or ("excluded_title" if title_reason else "other")] += 1
        if fit is not None:
            passed_mandatory += 1
            met_threshold += fit["fit_percent"] >= cfg.MIN_FIT_PERCENT
            gaps.update(skill for skill in set(fit["missing"]) if skill in patterns)
    funnel: ScanFunnel = {
        "fetched": fetched,
        "unique": len(postings),
        "passed_age": passed_age,
        "passed_mandatory": passed_mandatory,
        "met_threshold": met_threshold,
    }
    return funnel, rejections, demand, gaps


def _scan_diagnostics(fetched: int, postings: Mapping[str, PostingAssessment]) -> ScanDiagnostics:
    funnel, rejections, demand, gaps = _collect_scan_counters(fetched, postings)
    return {
        "funnel": funnel,
        "top_rejections": _top_diagnostic_rows(rejections),
        "top_demanded_skills": _top_diagnostic_rows(demand),
        "top_skill_gaps": _top_diagnostic_rows(gaps),
    }


def _write_health_summary(
    health: Mapping[str, Mapping[str, int]], rates: Counter[str], strings: Mapping[str, str],
    diagnostics: ScanDiagnostics, locale: str,
) -> None:
    rows = [f"\n## {strings['health_heading']}", "", strings["health_table"], "| --- | ---: | ---: | ---: |"]
    for label, item in sorted(health.items()):
        rows.append(f"| {label} | {item['jobs']} | {item['errors']} | {item['zero_runs']} |")
    rows.extend(("", f"### {strings['rate_heading']}", ""))
    rows.extend(f"- `{key}`: {count}" for key, count in sorted(rates.items()))
    if not rates:
        rows.append(strings["none"])
    labels = SCAN_DIAGNOSTIC_LABELS.get(locale, SCAN_DIAGNOSTIC_LABELS["en-US"])
    rows.extend(("", f"## {labels['diagnostics']}", ""))
    rows.extend(f"- {labels[key]}: {count}" for key, count in diagnostics["funnel"].items())
    for key, entries in (
        ("top_rejections", diagnostics["top_rejections"]),
        ("top_demanded_skills", diagnostics["top_demanded_skills"]),
        ("top_skill_gaps", diagnostics["top_skill_gaps"]),
    ):
        rows.extend(("", f"### {labels[key]}", ""))
        rows.extend(f"- {labels[item['label']] if key == 'top_rejections' else item['label']}: {item['count']}"
                    for item in entries)
        if not entries:
            rows.append(strings["none"])
    _append_step_summary("\n".join(rows) + "\n")


def _job_digest_line(
    item: tuple[float, str, str, str, dict, dict, str, str], *, locale: str = "en-US",
    connection_names: object = None,
) -> str:
    fit_pct, _, company, title, job, _, salary, _ = item
    line = f"[{fit_pct}% FIT] {company} - {title} ({job.get('location', '')}) | Salary: {salary} | Apply: {job['url']}"
    if referral := _referral_label(company, locale, connection_names, names_only=True):
        line += f" | {referral}"
    labels = JOB_ALERT_LABELS.get(locale, JOB_ALERT_LABELS["en-US"])
    line += f" | {labels[company_disclosure(company)]}"
    if (reviews := resolve_glassdoor_url(company)) is not None:
        label = labels["glassdoor"]
        line += f" | {label}: {reviews}"
    elif (search := company_search_url(company)) is not None:
        label = labels["company_search"]
        line += f" | {label}: {search}"
    return line


def _persist_telegram_digest(
    items: list[tuple[float, str, str, str, dict, dict, str, str]], strings: Mapping[str, str], locale: str,
) -> str:
    repo, run_id = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_RUN_ID", "")
    if os.environ.get("GITHUB_ACTIONS") != "true" or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo, re.ASCII):
        return ""
    if not re.fullmatch(r"[0-9]+", run_id):
        return ""
    # Indented code lines render scraped data literally (no Markdown, HTML, or mentions).
    # Flatten newlines and controls supplied by the source so they cannot escape the block.
    lines = ["    " + " ".join(_job_digest_line(item, locale=locale).split()) for item in items]
    text = f"\n## {strings['digest_heading']}\n\n" + "\n".join(lines) + "\n"
    return f"{PROTO}github.com/{repo}/actions/runs/{run_id}" if _append_step_summary(text) else ""


def _export_matches(
    postings: Mapping[str, PostingAssessment], seen: Mapping[str, object], *, now: datetime,
    diagnostics: ScanDiagnostics, connection_names: object = None,
) -> None:
    rows: list[dict[str, object]] = []
    for key, posting in postings.items():
        fit = posting.fit
        if fit is None or fit["fit_percent"] < cfg.MIN_FIT_PERCENT:
            continue
        history = seen.get(key)
        first_seen = None
        if isinstance(history, dict):
            first_seen = utc_timestamp(history.get("first_seen")) or utc_timestamp(history.get("ts"))
        rows.append({
            "id": key, "title": posting.title, "company": posting.company.strip() or "Undisclosed",
            "location": posting.location,
            "source": posting.job.get("source"), "url": posting.url, "fit_percent": fit["fit_percent"],
            "salary_info": assess_salary(posting.description)[1], "matched_at": first_seen,
            "description_excerpt": job_description_excerpt(posting.description),
            "matched_skills": list(fit.get("top_ats", ())),
            "missing_skills": list(fit.get("missing", ())),
        })
    def details(company: str) -> tuple[int, list[str]]:
        names = _matching_connection_names(company, connection_names)
        return max(referral_count(company), len(names)), names

    write_matches(MATCHES_PATH, rows, now=now, connection_details=details, diagnostics=diagnostics)


def run_monitor(*, export_local: bool = False) -> None:
    enforce_private_actions_guard()
    prof = cfg.load_runtime_profile()
    tok, cid = os.environ.get("TELEGRAM_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
    use_email = (prof.get("notification_channel") == "email") or (not tok and bool(os.environ.get("GMAIL_USER")))
    seen = load_seen_jobs()
    initial_rates = RATE_LIMIT_STATS.copy()
    raw_jobs, health = collect_sources(prof)
    language = prof.get("language")
    locale = language if isinstance(language, str) else "en-US"
    strings = MONITOR_STRINGS.get(locale, MONITOR_STRINGS["en-US"])
    health = _update_source_health(seen, health)
    pending = sorted(label for label, item in health.items() if item["zero_runs"] >= 3 and not item["warned"])

    logger.info(f"Collected {len(raw_jobs)} raw job postings.")
    evaluated_jobs, approved_jobs = [], []
    scan_now = datetime.now(UTC)
    exporting = export_enabled(export_local)
    connection_names = prof.get("network_connection_names")
    postings, _, _ = assess_unique_postings(
        raw_jobs, resume_text=get_full_resume_text(), target_region=prof.get("target_region"), now=scan_now,
    )
    diagnostics = _scan_diagnostics(len(raw_jobs), postings)
    _write_health_summary(health, RATE_LIMIT_STATS - initial_rates, strings, diagnostics, locale)
    if exporting:
        _export_matches(postings, seen, now=scan_now, diagnostics=diagnostics, connection_names=connection_names)
    # Preserve alert suppression if any complete copy of an identity was already seen.
    for job in raw_jobs:
        company, title, url = (_source_text(job.get(key)).strip() for key in ("company", "title", "url"))
        if company and title and url:
            key = compute_posting_hash(job)
            if key in postings and was_job_seen(seen, company, title, job_hash=key):
                postings.pop(key)
    for h, candidate in postings.items():
        fit = candidate.fit
        if fit is None:
            continue
        evaluated_jobs.append({"hash": h, "missing": fit["missing"]})
        if fit["fit_percent"] < cfg.MIN_FIT_PERCENT:
            continue
        schedule = analyze_and_validate_schedule(candidate.description, now=scan_now)[1]
        salary = _salary_display(candidate.description, strings)
        approved_jobs.append((
            fit["fit_percent"], h, candidate.company, candidate.title, candidate.job, fit, salary, schedule,
        ))

    approved_jobs.sort(key=lambda x: (*job_rank_key(x[0], x[2]), x[1]), reverse=True)
    upskill_txt = build_upskilling_summary(evaluated_jobs)
    sent = 0
    try:
        if prof.get("notification_channel") == "none":
            logger.info("Notification delivery disabled by the profile.")
        elif use_email:
            if approved_jobs:
                subject = f"AI Job Radar: {len(approved_jobs)} new job matches"
                body = "\n\n".join(
                    _job_digest_line(item, locale=locale, connection_names=connection_names) for item in approved_jobs
                )
            else:
                subject = "AI Job Radar: Scan completed (No new matches)"
                body = strings["no_matches"].format(count=len(raw_jobs))
            if send_email_digest(subject, body + (f"\n\n---\n{upskill_txt}" if upskill_txt else "")):
                for _, h, c, t, *_ in approved_jobs:
                    seen[h] = seen_job_record(c, t)
                sent = len(approved_jobs)
        elif tok and cid:
            messages = []
            limit = max(0, cfg.MAX_TELEGRAM_JOB_MESSAGES)
            undelivered = []
            for item in approved_jobs[:limit]:
                _, h, c, t, job, fit, salary, schedule = item
                referral_options = {"connection_names": connection_names} if connection_names else {}
                if send_telegram(tok, cid, job, fit, salary, schedule, locale=locale, **referral_options):
                    seen[h] = seen_job_record(c, t)
                    sent += 1
                    time.sleep(0.4)
                else:
                    undelivered.append(item)
            undelivered.extend(approved_jobs[limit:])
            digest_url = _persist_telegram_digest(undelivered, strings, locale) if undelivered else ""
            if undelivered:
                key = "overflow" if digest_url else "deferred"
                messages.append(strings[key].format(count=len(undelivered), url=digest_url))
            elif not approved_jobs:
                messages.append(strings["no_matches"].format(count=len(raw_jobs)))
            if pending:
                messages.append(strings["health"].format(sources=", ".join(pending)))
            if messages and _send_telegram_text(tok, cid, "\n".join(messages)):
                for label in pending:
                    health[label]["warned"] = True
                if digest_url:
                    # Do not suppress a future notification if the user never got the link.
                    for _, h, c, t, *_ in undelivered:
                        seen[h] = seen_job_record(c, t)
                    sent += len(undelivered)
            if upskill_txt:
                _send_telegram_text(tok, cid, upskill_txt)
    finally:
        save_seen_jobs(seen)
    logger.info("Completed. Delivered matches: %d", sent)


MAX_INGEST_SECONDS = 360


def parse_batch_arg(spec: str) -> tuple[int, int]:
    """Parse ``k/N`` batch specifier into ``(batch_index, batch_total)``."""
    parts = spec.strip().split("/")
    if len(parts) != 2:
        raise ValueError(f"Invalid --batch format {spec!r}; expected k/N (e.g. 1/6)")
    idx, total = int(parts[0]), int(parts[1])
    if total < 1 or idx < 1 or idx > total:
        raise ValueError(f"Batch {idx}/{total} out of valid range")
    return idx, total


def _collect_non_catalog_jobs(prof: Mapping[str, object]) -> list[dict[str, Any]]:
    """Collect aggregators and discovered JSON-LD pages for batch 1 of a staggered cycle."""
    tasks: list[tuple[str, Callable[..., SourceJobs], tuple[object, ...]]] = []
    now = datetime.now(UTC)
    for career_url in active_discovered_urls(now):
        tasks.append((DISCOVERED_CAREER_SOURCE, fetch_discovered_career_page, (career_url,)))
    if cfg.GUPY_SHORT_QUERIES:
        tasks.append(("Gupy", fetch_gupy, (tuple(cfg.GUPY_SHORT_QUERIES),)))
    tasks.extend([
        ("RemoteOK", fetch_remoteok, ()),
        ("WeWorkRemotely", fetch_weworkremotely, ()),
        ("Jobicy LATAM", fetch_jobicy, ()),
        ("Remotive (USD)", fetch_remotive, ()),
        ("Himalayas (USD)", fetch_himalayas, ()),
    ])
    linkedin_queries = _linkedin_queries()
    if linkedin_queries:
        linkedin_query = linkedin_queries[0] if len(linkedin_queries) == 1 else linkedin_queries
        tasks.append(("LinkedIn", fetch_linkedin, (linkedin_query, prof.get("target_region") or "Brazil")))

    raw_jobs: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(cfg.MAX_WORKERS, 6)) as pool:
        futures = {pool.submit(fetch, *args): label for label, fetch, args in tasks}
        for future in as_completed(futures):
            label = futures[future]
            try:
                jobs = future.result()
            except Exception as exc:
                logger.warning("[BATCH AGGREGATOR] %s failed (%s)", label, type(exc).__name__)
                continue
            if isinstance(jobs, list):
                raw_jobs.extend(j for j in jobs if isinstance(j, dict))
    return raw_jobs


def _export_staged_matches(
    payload: batch_staging.MergedDispatchPayload,
    seen: Mapping[str, object],
    *,
    now: datetime,
    connection_names: object = None,
    matches_path: Path | None = None,
) -> None:
    """Export schema_version=1 matches snapshot from merged staggered batch results."""
    rows: list[dict[str, object]] = []
    for cand in payload["candidates"]:
        key = cand["id"]
        history = seen.get(key)
        first_seen = None
        if isinstance(history, dict):
            first_seen = utc_timestamp(history.get("first_seen")) or utc_timestamp(history.get("ts"))
        rows.append({
            "id": key,
            "title": cand["title"],
            "company": cand["company"],
            "location": cand["location"],
            "source": cand["source"],
            "url": cand["url"],
            "fit_percent": cand["fit_percent"],
            "salary_info": cand["salary_info"],
            "matched_at": first_seen or cand["matched_at"],
            "description_excerpt": cand["description_excerpt"],
            "matched_skills": list(cand.get("top_ats", ())),
            "missing_skills": list(cand.get("missing", ())),
        })

    funnel_raw = payload["funnel"]
    funnel: ScanFunnel = {
        "fetched": int(funnel_raw.get("fetched", 0)),
        "unique": int(funnel_raw.get("unique", 0)),
        "passed_age": int(funnel_raw.get("passed_age", 0)),
        "passed_mandatory": int(funnel_raw.get("passed_mandatory", 0)),
        "met_threshold": int(funnel_raw.get("met_threshold", 0)),
    }
    valid_rejections = set(_REJECTION_CODES.values()) | {"excluded_title", "other"}
    clean_rejections = Counter(
        {k: v for k, v in payload["rejection_counts"].items() if k in valid_rejections and v > 0}
    )
    clean_demand = Counter(
        {k: v for k, v in payload["demanded_skills"].items() if is_diagnostic_skill(k) and v > 0}
    )
    clean_gaps = Counter(
        {k: v for k, v in payload["gap_skills"].items() if is_diagnostic_skill(k) and v > 0}
    )
    diagnostics: ScanDiagnostics = {
        "funnel": funnel,
        "top_rejections": _top_diagnostic_rows(clean_rejections),
        "top_demanded_skills": _top_diagnostic_rows(clean_demand),
        "top_skill_gaps": _top_diagnostic_rows(clean_gaps),
    }

    def details(company: str) -> tuple[int, list[str]]:
        names = _matching_connection_names(company, connection_names)
        return max(referral_count(company), len(names)), names

    target = matches_path if matches_path is not None else MATCHES_PATH
    write_matches(target, rows, now=now, connection_details=details, diagnostics=diagnostics)


def run_ingest_batch(
    *,
    batch_index: int,
    batch_total: int = batch_staging.DEFAULT_BATCH_TOTAL,
    max_seconds: int = MAX_INGEST_SECONDS,
    catalog_path: Path | None = None,
    staging_path: Path | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Run one staggered ingest slice (1/N..N/N), stage compact matches, and update passive board health."""
    enforce_private_actions_guard()
    reset_host_circuit_breakers()
    prof = cfg.load_runtime_profile()
    now_utc = (now or datetime.now(UTC)).astimezone(UTC)
    cycle_id = batch_staging.cycle_id_for(now_utc)
    target_region = prof.get("target_region")
    region_str = target_region if isinstance(target_region, str) else None

    target_cat = catalog_path if catalog_path is not None else company_catalog.CATALOG_PATH
    all_entries = company_catalog.load_unified_entries(catalog_path=target_cat, include_quarantined=True)
    by_id: dict[str, company_catalog.CatalogEntry] = {
        e["id"]: company_catalog._copy_entry(e) for e in all_entries
    }
    batch_slice = company_catalog.slice_entries_for_batch(all_entries, batch_index, batch_total)

    logger.info(
        "[INGEST %d/%d] Cycle %s: %d active catalog boards scheduled (budget=%ds).",
        batch_index,
        batch_total,
        cycle_id,
        len(batch_slice),
        max_seconds,
    )

    started = time.monotonic()
    raw_jobs: list[dict[str, Any]] = []
    by_source: Counter[str] = Counter()
    boards_checked = 0
    boards_failed = 0
    budget_exceeded = False

    if batch_index == 1:
        agg_jobs = _collect_non_catalog_jobs(prof)
        raw_jobs.extend(agg_jobs)
        for job in agg_jobs:
            by_source[str(job.get("source") or "Aggregator")] += 1

    def _fetch_one(
        entry: company_catalog.CatalogEntry,
    ) -> tuple[company_catalog.CatalogEntry, ats_adapters.FetchResult]:
        result = ats_adapters.fetch_catalog_entry(
            entry,
            target_region=region_str,
            http_get=safe_get,
            http_post=safe_post,
            robots_allow=_robots_allow_career_page,
        )
        return entry, result

    chunk_size = max(1, min(cfg.MAX_WORKERS, 6))
    for offset in range(0, len(batch_slice), chunk_size):
        if (time.monotonic() - started) >= max_seconds:
            budget_exceeded = True
            logger.warning(
                "[INGEST %d/%d] Time budget (%ds) reached after %d/%d boards.",
                batch_index,
                batch_total,
                max_seconds,
                boards_checked,
                len(batch_slice),
            )
            break
        chunk = batch_slice[offset : offset + chunk_size]
        with ThreadPoolExecutor(max_workers=chunk_size) as pool:
            futures = [pool.submit(_fetch_one, entry) for entry in chunk]
            for fut in as_completed(futures):
                try:
                    entry, res = fut.result()
                except Exception as exc:
                    boards_failed += 1
                    logger.warning(
                        "[INGEST %d/%d] Adapter worker failed (%s)", batch_index, batch_total, type(exc).__name__,
                    )
                    continue
                boards_checked += 1
                updated = company_catalog.record_fetch_outcome(
                    entry,
                    http_status=res["http_status"],
                    job_count=len(res["jobs"]),
                    error=res["error"],
                    now=now_utc,
                )
                by_id[entry["id"]] = updated
                if res["error"] and res["http_status"] not in (200, 429, 999):
                    boards_failed += 1
                for norm_job in res["jobs"]:
                    job_dict: dict[str, Any] = {
                        "source": norm_job["source"],
                        "company": norm_job["company"],
                        "title": norm_job["title"],
                        "location": norm_job["location"],
                        "url": norm_job["url"],
                        "description": norm_job["description"],
                        "published_dt": norm_job["published_dt"],
                    }
                    raw_jobs.append(job_dict)
                    by_source[str(job_dict.get("source") or entry["ats"])] += 1

    company_catalog.save_catalog(list(by_id.values()), path=target_cat, now=now_utc)

    postings, _, _ = assess_unique_postings(
        raw_jobs,
        resume_text=get_full_resume_text(),
        target_region=region_str,
        now=now_utc,
    )
    funnel, rejections, demand, gaps = _collect_scan_counters(len(raw_jobs), postings)

    staged_candidates: list[dict[str, Any]] = []
    evaluated_gaps: list[dict[str, Any]] = []
    matched_by_source: Counter[str] = Counter()

    for h, candidate in postings.items():
        fit = candidate.fit
        if fit is None:
            continue
        evaluated_gaps.append({"hash": h, "missing": list(fit["missing"])})
        if fit["fit_percent"] < cfg.MIN_FIT_PERCENT:
            continue
        matched_by_source[str(candidate.job.get("source") or "Unknown")] += 1
        schedule = analyze_and_validate_schedule(candidate.description, now=now_utc)[1]
        salary_meets, salary_amount = assess_salary(candidate.description)
        staged_candidates.append({
            "id": h,
            "title": candidate.title,
            "company": candidate.company,
            "location": candidate.location,
            "source": str(candidate.job.get("source") or "Unknown"),
            "url": candidate.url,
            "fit_percent": float(fit["fit_percent"]),
            "salary_info": salary_amount,
            "salary_meets": salary_meets,
            "matched_at": now_utc.isoformat(),
            "description_excerpt": job_description_excerpt(candidate.description),
            "schedule": schedule,
            "top_ats": list(fit["top_ats"]),
            "missing": list(fit["missing"]),
        })

    funnel_map: dict[str, int] = {
        "fetched": funnel["fetched"],
        "unique": funnel["unique"],
        "passed_age": funnel["passed_age"],
        "passed_mandatory": funnel["passed_mandatory"],
        "met_threshold": funnel["met_threshold"],
    }
    staging = batch_staging.load_staging(staging_path)
    updated_staging = batch_staging.record_batch_result(
        staging,
        cycle_id=cycle_id,
        batch_index=batch_index,
        batch_total=batch_total,
        candidates=staged_candidates,
        evaluated_gaps=evaluated_gaps,
        funnel=funnel_map,
        by_source=by_source,
        matched_by_source=matched_by_source,
        rejection_counts=rejections,
        demanded_skills=demand,
        gap_skills=gaps,
        boards_checked=boards_checked,
        boards_failed=boards_failed,
        budget_exceeded=budget_exceeded,
        now=now_utc,
    )
    batch_staging.save_staging(updated_staging, staging_path, now=now_utc)
    logger.info(
        "[INGEST %d/%d] Cycle %s complete: checked=%d failed=%d raw=%d staged_matches=%d budget_exceeded=%s",
        batch_index,
        batch_total,
        cycle_id,
        boards_checked,
        boards_failed,
        len(raw_jobs),
        len(staged_candidates),
        budget_exceeded,
    )
    return {
        "cycle_id": cycle_id,
        "batch_index": batch_index,
        "batch_total": batch_total,
        "boards_checked": boards_checked,
        "boards_failed": boards_failed,
        "raw_jobs": len(raw_jobs),
        "staged_matches": len(staged_candidates),
        "budget_exceeded": budget_exceeded,
    }


def run_dispatch(
    *,
    export_local: bool = False,
    expected_total: int = batch_staging.DEFAULT_BATCH_TOTAL,
    staging_path: Path | None = None,
    matches_path: Path | None = None,
    seen_path: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Consolidate staged ingest batches and perform a single idempotent daily dispatch."""
    enforce_private_actions_guard()
    prof = cfg.load_runtime_profile()
    now_utc = (now or datetime.now(UTC)).astimezone(UTC)
    cycle_id = batch_staging.cycle_id_for(now_utc)
    language = prof.get("language")
    locale = language if isinstance(language, str) else "en-US"
    strings = MONITOR_STRINGS.get(locale, MONITOR_STRINGS["en-US"])

    staging = batch_staging.load_staging(staging_path)
    payload = batch_staging.merge_undispatched_cycles(staging, cycle_id, expected_total=expected_total)
    if payload["already_dispatched"]:
        logger.info("[DISPATCH] Cycle %s already dispatched; skipping duplicate send.", cycle_id)
        return {"cycle_id": cycle_id, "already_dispatched": True, "sent": 0, "is_degraded": False}

    effective_seen_path = seen_path if seen_path is not None else cfg.SEEN_JOBS_PATH
    seen = load_seen_jobs(effective_seen_path)
    connection_names = prof.get("network_connection_names")

    if export_enabled(export_local):
        _export_staged_matches(
            payload,
            seen,
            now=now_utc,
            connection_names=connection_names,
            matches_path=matches_path,
        )

    approved_jobs: list[tuple[float, str, str, str, dict[Any, Any], dict[Any, Any], str, str]] = []
    for cand in payload["candidates"]:
        h = cand["id"]
        company, title = cand["company"], cand["title"]
        if was_job_seen(seen, company, title, job_hash=h):
            continue
        job_dict: dict[Any, Any] = {
            "company": company,
            "title": title,
            "location": cand["location"],
            "source": cand["source"],
            "url": cand["url"],
            "description": cand["description_excerpt"],
        }
        fit_dict: dict[Any, Any] = {
            "fit_percent": cand["fit_percent"],
            "top_ats": list(cand["top_ats"]),
            "missing": list(cand["missing"]),
        }
        sal_info = cand["salary_info"]
        sal_meets = cand.get("salary_meets")
        if sal_info and sal_info != "Not disclosed":
            if isinstance(sal_meets, bool):
                salary_display = strings["salary_meets" if sal_meets else "salary_below"].format(amount=sal_info)
            else:
                salary_display = _salary_display(sal_info, strings)
        else:
            salary_display = strings["salary_unknown"]
        schedule = cand["schedule"] or "Flexible / async timezone"
        approved_jobs.append((cand["fit_percent"], h, company, title, job_dict, fit_dict, salary_display, schedule))

    approved_jobs.sort(key=lambda x: (*job_rank_key(x[0], x[2]), x[1]), reverse=True)
    upskill_txt = build_upskilling_summary(payload["evaluated_gaps"])

    degraded_notice = ""
    if payload["is_degraded"]:
        missing_str = ", ".join(str(b) for b in payload["missing_batches"]) or strings["none"]
        degraded_notice = strings["partial_batch_coverage"].format(
            completed=len(payload["completed_batches"]),
            expected=payload["expected_total"],
            cycle=cycle_id,
            missing=missing_str,
        )

    tok, cid = os.environ.get("TELEGRAM_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
    use_email = (prof.get("notification_channel") == "email") or (not tok and bool(os.environ.get("GMAIL_USER")))
    sent = 0
    dispatched_ok = False

    try:
        if prof.get("notification_channel") == "none":
            logger.info("[DISPATCH] Notification delivery disabled by the profile.")
            dispatched_ok = True
        elif use_email:
            if approved_jobs:
                subject = f"AI Job Radar: {len(approved_jobs)} new job matches"
                body = "\n\n".join(
                    _job_digest_line(item, locale=locale, connection_names=connection_names) for item in approved_jobs
                )
            else:
                subject = "AI Job Radar: Scan completed (No new matches)"
                body = strings["no_matches"].format(count=payload["funnel"]["fetched"])
            if degraded_notice:
                body = f"{degraded_notice}\n\n{body}"
            if send_email_digest(subject, body + (f"\n\n---\n{upskill_txt}" if upskill_txt else "")):
                for _, h, c, t, *_ in approved_jobs:
                    seen[h] = seen_job_record(c, t)
                sent = len(approved_jobs)
                dispatched_ok = True
        elif tok and cid:
            messages: list[str] = []
            limit = max(0, cfg.MAX_TELEGRAM_JOB_MESSAGES)
            undelivered = []
            for item in approved_jobs[:limit]:
                _, h, c, t, job, fit, salary, schedule = item
                referral_options = {"connection_names": connection_names} if connection_names else {}
                if send_telegram(tok, cid, job, fit, salary, schedule, locale=locale, **referral_options):
                    seen[h] = seen_job_record(c, t)
                    sent += 1
                    time.sleep(0.4)
                else:
                    undelivered.append(item)
            undelivered.extend(approved_jobs[limit:])
            digest_url = _persist_telegram_digest(undelivered, strings, locale) if undelivered else ""
            if undelivered:
                key = "overflow" if digest_url else "deferred"
                messages.append(strings[key].format(count=len(undelivered), url=digest_url))
            elif not approved_jobs:
                messages.append(strings["no_matches"].format(count=payload["funnel"]["fetched"]))
            if degraded_notice:
                messages.append(degraded_notice)
            summary_ok = True
            if messages:
                summary_ok = _send_telegram_text(tok, cid, "\n".join(messages))
                if summary_ok and digest_url:
                    for _, h, c, t, *_ in undelivered:
                        seen[h] = seen_job_record(c, t)
                    sent += len(undelivered)
            if upskill_txt:
                _send_telegram_text(tok, cid, upskill_txt)
            dispatched_ok = summary_ok or sent > 0
        else:
            logger.info("[DISPATCH] No notification credentials configured; marking staged cycle processed.")
            dispatched_ok = True
    finally:
        save_seen_jobs(seen, effective_seen_path)

    if dispatched_ok and payload["cycle_ids"]:
        marked = batch_staging.mark_cycles_dispatched(staging, payload["cycle_ids"], now=now_utc)
        batch_staging.save_staging(marked, staging_path, now=now_utc)

    logger.info(
        "[DISPATCH] Cycle %s done: batches=%d/%d sent=%d degraded=%s",
        cycle_id,
        len(payload["completed_batches"]),
        payload["expected_total"],
        sent,
        payload["is_degraded"],
    )
    return {
        "cycle_id": cycle_id,
        "already_dispatched": False,
        "sent": sent,
        "completed_batches": payload["completed_batches"],
        "missing_batches": payload["missing_batches"],
        "is_degraded": payload["is_degraded"],
    }


def run_health_check(
    *,
    check_all: bool = False,
    dry_run: bool = False,
    max_relocations: int = board_health.MAX_RELOCATIONS_PER_RUN,
    max_seconds: int = 300,
    catalog_path: Path | None = None,
    report_path: Path | None = None,
    now: datetime | None = None,
) -> board_health.HealthSweepReport:
    """Run catalog board reachability and fail-closed self-healing relocation sweep."""
    enforce_private_actions_guard()
    reset_host_circuit_breakers()
    if dry_run:
        from tempfile import TemporaryDirectory

        src_cat = catalog_path if catalog_path is not None else company_catalog.CATALOG_PATH
        with TemporaryDirectory(prefix="board-health-dry-run-") as tmpdir:
            tmp_root = Path(tmpdir)
            tmp_cat = tmp_root / "company_catalog.json"
            tmp_rep = tmp_root / "board_health_report.json"
            if src_cat.exists() and not src_cat.is_symlink() and src_cat.is_file():
                tmp_cat.write_bytes(src_cat.read_bytes())
            return board_health.run_health_and_relocation_sweep(
                catalog_path=tmp_cat,
                report_path=tmp_rep,
                max_relocations=max_relocations,
                max_seconds=max_seconds,
                check_all_active=check_all,
                now=now,
            )
    return board_health.run_health_and_relocation_sweep(
        catalog_path=catalog_path,
        report_path=report_path,
        max_relocations=max_relocations,
        max_seconds=max_seconds,
        check_all_active=check_all,
        now=now,
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Scan job sources and send configured notifications")
    parser.add_argument(
        "--mode",
        choices=("full", "ingest", "dispatch", "dispatch-or-full", "health"),
        default="full",
        help="Execution mode (default: full)",
    )
    parser.add_argument("--batch", default="1/6", help="Batch slice k/N for --mode ingest (default: 1/6)")
    parser.add_argument(
        "--max-seconds",
        type=int,
        default=MAX_INGEST_SECONDS,
        help="Time budget in seconds for ingest or health mode",
    )
    parser.add_argument("--check-all", action="store_true", help="Probe all active catalog boards in --mode health")
    parser.add_argument("--dry-run", action="store_true", help="Run --mode health without mutating catalog files")
    parser.add_argument("--export-local", action="store_true", help="Write the dashboard snapshot to local data/")
    args = parser.parse_args()

    if args.mode == "ingest":
        b_idx, b_total = parse_batch_arg(args.batch)
        run_ingest_batch(batch_index=b_idx, batch_total=b_total, max_seconds=max(30, args.max_seconds))
    elif args.mode == "dispatch":
        run_dispatch(export_local=args.export_local)
    elif args.mode == "dispatch-or-full":
        enforce_private_actions_guard()
        staging_state = batch_staging.load_staging()
        if batch_staging.has_pending_staged_cycle(staging_state, batch_staging.cycle_id_for()):
            run_dispatch(export_local=args.export_local)
        else:
            run_monitor(export_local=args.export_local)
    elif args.mode == "health":
        run_health_check(check_all=args.check_all, dry_run=args.dry_run, max_seconds=max(30, args.max_seconds))
    else:
        run_monitor(export_local=args.export_local)
