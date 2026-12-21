"""Reachability probing and fail-closed self-healing address relocation."""

from __future__ import annotations

import html as html_lib
import json
import os
import re
import time
import urllib.parse
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Literal, TypedDict

import ats_adapters
import ats_registry
import career_pages_registry as cpr
import company_catalog
from i18n import BOARD_HEALTH_LABELS
from outbound_https import OutboundPolicyError, https_target

PROTO = "https://"
HEALTH_REPORT_PATH = Path("state/board_health_report.json")
MAX_RELOCATIONS_PER_RUN = 40
QUARANTINE_RECHECK_DAYS = 30

_BING_ITEM_RE = re.compile(r"<item>(.*?)</item>", re.I | re.S)
_BING_LINK_RE = re.compile(r"<link>(.*?)</link>", re.I | re.S)

_SHARED_JOB_HOSTS: tuple[str, ...] = (
    "greenhouse.io",
    "lever.co",
    "ashbyhq.com",
    "smartrecruiters.com",
    "myworkdayjobs.com",
    "workable.com",
    "recruitee.com",
    "inhire.app",
    "gupy.io",
    "icims.com",
    "jobvite.com",
    "bamboohr.com",
    "breezy.hr",
    "linkedin.com",
    "glassdoor.com",
    "glassdoor.com.br",
    "indeed.com",
)

_GENERIC_PLACEHOLDER_SLUGS: frozenset[str] = frozenset(
    {
        "company",
        "embed",
        "jobs",
        "job",
        "api",
        "careers",
        "career",
        "apply",
        "role",
        "roles",
        "vagas",
        "example",
        "test",
        "boards",
        "job-boards",
        "postings",
        "en",
        "en-us",
        "pt-br",
    }
)

_RELOC_PROBE_PROVIDERS: tuple[company_catalog.SupportedAts, ...] = (
    "greenhouse",
    "ashby",
    "lever",
    "lever_eu",
    "smartrecruiters",
    "workable",
    "recruitee",
    "inhire",
)


class ProbeOutcome(TypedDict):
    ok: bool
    http_status: int | None
    job_count: int
    board_name: str
    error: str | None


RelocationAction = Literal["recovered", "rate_limited", "relocated", "quarantined", "skipped_budget"]


class RelocationEvent(TypedDict):
    old_id: str
    new_id: str | None
    company: str
    action: RelocationAction
    reason: str
    job_count: int


class HealthSweepReport(TypedDict):
    schema_version: Literal[1]
    checked_at: str
    checked_count: int
    recovered_count: int
    relocated_count: int
    quarantined_count: int
    rate_limited_count: int
    skipped_budget_count: int
    active_count: int
    total_quarantined: int
    events: list[RelocationEvent]


def _default_get(url: str, **kwargs: Any) -> ats_adapters.HttpResponse | None:
    import job_monitor as jm

    return jm.safe_get(url, **kwargs)


def _default_post(url: str, **kwargs: Any) -> ats_adapters.HttpResponse | None:
    import job_monitor as jm

    return jm.safe_post(url, **kwargs)


def _default_robots_allow(url: str, host: str) -> bool:
    import job_monitor as jm

    return jm._robots_allow_career_page(url, host)


def probe_target(
    ats: company_catalog.SupportedAts,
    slug: str,
    *,
    endpoint: str | None = None,
    base_url: str | None = None,
    careers_url: str | None = None,
    http_get: ats_adapters.HttpGetFn,
    http_post: ats_adapters.HttpPostFn,
    robots_allow: Callable[[str, str], bool] | None = None,
) -> ProbeOutcome:
    """Perform a fast, pinned-HTTPS reachability + job-count probe without detail fanout."""
    qslug = urllib.parse.quote(slug)
    try:
        if ats in ("greenhouse", "greenhouse_eu"):
            host = "boards-api.eu.greenhouse.io" if ats == "greenhouse_eu" else "boards-api.greenhouse.io"
            r = http_get(
                f"{PROTO}{host}/v1/boards/{qslug}/jobs", timeout=8, max_retries=1, ats=ats, allow_redirects=False
            )
            if r is None:
                return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error="no_response")
            if r.status_code != 200:
                return ProbeOutcome(
                    ok=False, http_status=r.status_code, job_count=0, board_name="", error=f"http_{r.status_code}"
                )
            data = r.json()
            jobs = data.get("jobs", []) if isinstance(data, dict) else []
            bname = str(data.get("name") or "") if isinstance(data, dict) else ""
            cnt = len(jobs) if isinstance(jobs, list) else 0
            return ProbeOutcome(
                ok=cnt > 0, http_status=200, job_count=cnt, board_name=bname, error=None if cnt > 0 else "empty"
            )

        if ats == "ashby":
            r = http_get(
                f"{PROTO}api.ashbyhq.com/posting-api/job-board/{qslug}",
                timeout=8,
                max_retries=1,
                ats="ashby",
                allow_redirects=False,
            )
            if r is None:
                return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error="no_response")
            if r.status_code != 200:
                return ProbeOutcome(
                    ok=False, http_status=r.status_code, job_count=0, board_name="", error=f"http_{r.status_code}"
                )
            data = r.json()
            jobs = data.get("jobs", []) if isinstance(data, dict) else []
            cnt = len(jobs) if isinstance(jobs, list) else 0
            return ProbeOutcome(
                ok=cnt > 0, http_status=200, job_count=cnt, board_name="", error=None if cnt > 0 else "empty"
            )

        if ats in ("lever", "lever_eu"):
            host = "api.eu.lever.co" if ats == "lever_eu" else "api.lever.co"
            r = http_get(
                f"{PROTO}{host}/v0/postings/{qslug}?mode=json",
                timeout=8,
                max_retries=1,
                ats=ats,
                allow_redirects=False,
            )
            if r is None:
                return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error="no_response")
            if r.status_code != 200:
                return ProbeOutcome(
                    ok=False, http_status=r.status_code, job_count=0, board_name="", error=f"http_{r.status_code}"
                )
            data = r.json()
            cnt = len(data) if isinstance(data, list) else 0
            return ProbeOutcome(
                ok=cnt > 0, http_status=200, job_count=cnt, board_name="", error=None if cnt > 0 else "empty"
            )

        if ats == "smartrecruiters":
            r = http_get(
                f"{PROTO}api.smartrecruiters.com/v1/companies/{qslug}/postings?limit=1",
                timeout=8,
                max_retries=1,
                ats="smartrecruiters",
                allow_redirects=False,
            )
            if r is None:
                return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error="no_response")
            if r.status_code != 200:
                return ProbeOutcome(
                    ok=False, http_status=r.status_code, job_count=0, board_name="", error=f"http_{r.status_code}"
                )
            data = r.json()
            cnt = int(data.get("totalFound", len(data.get("content", [])))) if isinstance(data, dict) else 0
            return ProbeOutcome(
                ok=cnt > 0, http_status=200, job_count=cnt, board_name="", error=None if cnt > 0 else "empty"
            )

        if ats == "workable":
            r = http_post(
                f"{PROTO}apply.workable.com/api/v3/accounts/{qslug}/jobs",
                json_body={"query": "", "location": [], "department": [], "worktype": [], "remote": []},
                headers={"Content-Type": "application/json"},
                timeout=8,
                max_retries=1,
                ats="workable",
                allow_redirects=False,
            )
            if r is None:
                return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error="no_response")
            if r.status_code != 200:
                return ProbeOutcome(
                    ok=False, http_status=r.status_code, job_count=0, board_name="", error=f"http_{r.status_code}"
                )
            data = r.json()
            cnt = int(data.get("total", len(data.get("results", [])))) if isinstance(data, dict) else 0
            return ProbeOutcome(
                ok=cnt > 0, http_status=200, job_count=cnt, board_name="", error=None if cnt > 0 else "empty"
            )

        if ats == "recruitee":
            r = http_get(
                f"{PROTO}{qslug}.recruitee.com/api/offers/",
                timeout=8,
                max_retries=1,
                ats="recruitee",
                allow_redirects=False,
            )
            if r is None:
                return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error="no_response")
            if r.status_code != 200:
                return ProbeOutcome(
                    ok=False, http_status=r.status_code, job_count=0, board_name="", error=f"http_{r.status_code}"
                )
            data = r.json()
            offers = data.get("offers", []) if isinstance(data, dict) else []
            bname = ""
            if isinstance(offers, list) and offers and isinstance(offers[0], dict):
                bname = str(offers[0].get("company_name") or "")
            cnt = len(offers) if isinstance(offers, list) else 0
            return ProbeOutcome(
                ok=cnt > 0, http_status=200, job_count=cnt, board_name=bname, error=None if cnt > 0 else "empty"
            )

        if ats == "inhire":
            r = http_get(
                f"{PROTO}api.inhire.app/job-posts/public/pages",
                headers={"x-tenant": slug, "Accept": "application/json"},
                timeout=8,
                max_retries=1,
                ats="inhire",
                allow_redirects=False,
            )
            if r is None:
                return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error="no_response")
            if r.status_code != 200:
                return ProbeOutcome(
                    ok=False, http_status=r.status_code, job_count=0, board_name="", error=f"http_{r.status_code}"
                )
            data = r.json()
            items = (data.get("jobsPage") if isinstance(data, dict) else None) or []
            bname = str(data.get("tenantName") or "") if isinstance(data, dict) else ""
            cnt = len(items) if isinstance(items, list) else 0
            return ProbeOutcome(
                ok=cnt > 0, http_status=200, job_count=cnt, board_name=bname, error=None if cnt > 0 else "empty"
            )

        if ats == "workday":
            ep = endpoint or ""
            try:
                ep, host, _ = https_target(ep)
            except OutboundPolicyError:
                return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error="unsafe_endpoint")
            origin = f"https://{host}"
            hdr = {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Origin": origin,
                "Referer": base_url or origin,
            }
            r = http_post(
                ep,
                json_body={"appliedFacets": {}, "limit": 5, "offset": 0, "searchText": ""},
                headers=hdr,
                timeout=10,
                max_retries=1,
                host_policy={host}.__contains__,
                allow_redirects=False,
            )
            if r is None:
                return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error="no_response")
            if r.status_code != 200:
                return ProbeOutcome(
                    ok=False, http_status=r.status_code, job_count=0, board_name="", error=f"http_{r.status_code}"
                )
            data = r.json()
            cnt = int(data.get("total", len(data.get("jobPostings", [])))) if isinstance(data, dict) else 0
            return ProbeOutcome(
                ok=cnt > 0, http_status=200, job_count=cnt, board_name="", error=None if cnt > 0 else "empty"
            )

        if ats == "sigma_sitemap":
            url = endpoint or f"{PROTO}career.sigma.software/vacancy-sitemap.xml"
            r = http_get(url, timeout=10, max_retries=1, ats="sigma_sitemap", allow_redirects=False)
            if r is None:
                return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error="no_response")
            if r.status_code != 200:
                return ProbeOutcome(
                    ok=False, http_status=r.status_code, job_count=0, board_name="", error=f"http_{r.status_code}"
                )
            cnt = len(re.findall(r"<loc>https://career\.sigma\.software/vacancy/", r.text))
            return ProbeOutcome(
                ok=cnt > 0,
                http_status=200,
                job_count=cnt,
                board_name="Sigma Software",
                error=None if cnt > 0 else "empty",
            )

        if ats == "deel_careers":
            url = endpoint or f"{PROTO}www.deel.com/careers/"
            r = http_get(url, timeout=12, max_retries=1, ats="deel_careers", same_origin=True)
            if r is None:
                return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error="no_response")
            if r.status_code != 200:
                return ProbeOutcome(
                    ok=False, http_status=r.status_code, job_count=0, board_name="", error=f"http_{r.status_code}"
                )
            cnt = len(set(re.findall(r"jobs\.deel\.com/deel/job-details/[a-f0-9-]+", r.text)))
            return ProbeOutcome(
                ok=cnt > 0, http_status=200, job_count=cnt, board_name="Deel", error=None if cnt > 0 else "empty"
            )

        if ats == "amazon_jobs":
            url = (endpoint or f"{PROTO}www.amazon.jobs/en/search.json") + "?base_query=Support&result_limit=1"
            r = http_get(url, timeout=10, max_retries=1, ats="amazon_jobs", allow_redirects=False)
            if r is None:
                return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error="no_response")
            if r.status_code != 200:
                return ProbeOutcome(
                    ok=False, http_status=r.status_code, job_count=0, board_name="", error=f"http_{r.status_code}"
                )
            data = r.json()
            cnt = int(data.get("hits", len(data.get("jobs", [])))) if isinstance(data, dict) else 0
            return ProbeOutcome(
                ok=cnt > 0, http_status=200, job_count=cnt, board_name="Amazon", error=None if cnt > 0 else "empty"
            )

        if ats == "atlassian_careers":
            url = endpoint or f"{PROTO}www.atlassian.com/endpoint/careers/listings"
            r = http_get(url, timeout=12, max_retries=1, ats="atlassian_careers", allow_redirects=False)
            if r is None:
                return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error="no_response")
            if r.status_code != 200:
                return ProbeOutcome(
                    ok=False, http_status=r.status_code, job_count=0, board_name="", error=f"http_{r.status_code}"
                )
            data = r.json()
            cnt = len(data) if isinstance(data, list) else 0
            return ProbeOutcome(
                ok=cnt > 0, http_status=200, job_count=cnt, board_name="Atlassian", error=None if cnt > 0 else "empty"
            )

        if ats == "json_ld":
            raw_url = endpoint or careers_url or ""
            clean = cpr.safe_career_url(raw_url)
            if not clean:
                return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error="unsafe_url")
            canonical, host, _ = https_target(clean)
            if robots_allow is not None and not robots_allow(canonical, host):
                return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error="robots_disallowed")
            r = http_get(canonical, timeout=12, max_retries=1, host_policy={host}.__contains__, allow_redirects=False)
            if r is None:
                return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error="no_response")
            if r.status_code != 200:
                return ProbeOutcome(
                    ok=False, http_status=r.status_code, job_count=0, board_name="", error=f"http_{r.status_code}"
                )
            posts = cpr.extract_schema_org_jobpostings(r.text, canonical)
            cnt = len(posts)
            bname = posts[0]["company"] if posts else ""
            return ProbeOutcome(
                ok=cnt > 0, http_status=200, job_count=cnt, board_name=bname, error=None if cnt > 0 else "empty"
            )
    except Exception as exc:
        return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error=type(exc).__name__)

    return ProbeOutcome(ok=False, http_status=None, job_count=0, board_name="", error="unsupported_ats")


def probe_catalog_entry(
    entry: company_catalog.CatalogEntry,
    *,
    http_get: ats_adapters.HttpGetFn | None = None,
    http_post: ats_adapters.HttpPostFn | None = None,
    robots_allow: Callable[[str, str], bool] | None = None,
) -> ProbeOutcome:
    effective_robots = (
        robots_allow if robots_allow is not None else (_default_robots_allow if http_get is None else None)
    )
    return probe_target(
        entry["ats"],
        entry["slug"],
        endpoint=entry.get("endpoint"),
        base_url=entry.get("base_url"),
        careers_url=entry.get("careers_url"),
        http_get=http_get or _default_get,
        http_post=http_post or _default_post,
        robots_allow=effective_robots,
    )


def official_domain_matches_company(host: str, company: str) -> bool:
    """Verify that ``host`` belongs strictly to the target company brand."""
    clean_host = host.lower().removeprefix("www.").strip(".")
    if not clean_host or "." not in clean_host:
        return False
    if any(clean_host == s or clean_host.endswith("." + s) for s in _SHARED_JOB_HOSTS):
        return False
    if not cpr.public_company_host(clean_host):
        return False

    labels = clean_host.split(".")
    if len(labels) < 2:
        return False
    boundary = 3 if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in {"com", "co", "net", "org"} else 2
    prefix = labels[:-boundary]
    if prefix not in ([], ["careers"], ["career"], ["jobs"], ["join"], ["talent"], ["work"]):
        return False

    comp_key = cpr.company_key(company)
    if not comp_key:
        return False
    brand = re.sub(r"[^a-z0-9]", "", labels[-boundary])
    brand_with_tld = re.sub(r"[^a-z0-9]", "", labels[-boundary] + labels[-1]) if boundary == 2 else ""
    return brand in {comp_key, f"{comp_key}hq", f"with{comp_key}"} or brand_with_tld == comp_key


def generate_slug_candidates(company: str, old_slug: str = "") -> list[str]:
    """Generate ordered, SLUG_RE-safe candidate slugs derived from a company's brand."""
    raw_words = [w for w in re.split(r"[^a-z0-9]+", company.lower()) if w]
    filtered = [w for w in raw_words if w not in {"inc", "llc", "ltd", "corp", "corporation", "sa", "ltda", "group"}]
    words = filtered or raw_words
    compact = "".join(words)
    hyphen = "-".join(words)
    candidates: list[str] = []
    for base in dict.fromkeys(x for x in (old_slug.lower().strip(), compact, hyphen) if x):
        candidates.append(base)
        for suffix in ("jobs", "careers", "carreiras", "labs", "work", "hq", "inc"):
            if not base.endswith(suffix):
                candidates.append(f"{base}{suffix}")
                candidates.append(f"{base}-{suffix}")
        if not base.startswith("with"):
            candidates.append(f"with{base}")
    return [c for c in dict.fromkeys(candidates) if ats_registry.valid_slug(c) and c not in _GENERIC_PLACEHOLDER_SLUGS]


def brand_matches_candidate(
    company: str,
    candidate_slug: str,
    board_name: str = "",
    *,
    from_official_site: bool = False,
) -> bool:
    """Prevent hijacking an unrelated company's ATS board on slug collision."""
    slug_low = candidate_slug.lower().strip()
    if slug_low in _GENERIC_PLACEHOLDER_SLUGS:
        return False
    if from_official_site:
        if not board_name:
            return True
        ck = cpr.company_key(company)
        bk = cpr.company_key(board_name)
        return not (ck and bk and ck not in bk and bk not in ck)

    ck = cpr.company_key(company)
    sk = cpr.company_key(slug_low)
    if not ck or not sk:
        return False
    if len(ck) <= 3:
        slug_ok = sk == ck
    else:
        allowed = {
            ck,
            f"with{ck}",
            *(f"{ck}{sfx}" for sfx in ("jobs", "careers", "carreiras", "labs", "work", "hq", "inc")),
        }
        slug_ok = sk in allowed or ck == sk
    if not slug_ok:
        return False
    if board_name:
        bk = cpr.company_key(board_name)
        if bk and ck not in bk and bk not in ck:
            return False
    return True


class ExtractedTarget(TypedDict):
    ats: company_catalog.SupportedAts
    slug: str
    endpoint: str | None
    base_url: str | None
    careers_url: str | None


def extract_ats_targets_from_html(html: str, page_url: str, company: str) -> list[ExtractedTarget]:
    """Extract safe, verified ATS board URLs or Schema.org JSON-LD from an official career page."""
    targets: list[ExtractedTarget] = []
    seen: set[str] = set()

    def _add(
        ats: company_catalog.SupportedAts,
        slug: str,
        *,
        endpoint: str | None = None,
        base_url: str | None = None,
        careers_url: str | None = None,
    ) -> None:
        clean_slug = slug.lower().strip("/")
        if clean_slug in _GENERIC_PLACEHOLDER_SLUGS:
            return
        if ats != "json_ld" and not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{1,100}", clean_slug):
            return
        tid = company_catalog.entry_id(ats, clean_slug)
        if tid in seen:
            return
        seen.add(tid)
        targets.append(
            ExtractedTarget(
                ats=ats,
                slug=clean_slug,
                endpoint=endpoint,
                base_url=base_url,
                careers_url=careers_url,
            )
        )

    for m in re.finditer(r"https://(?:job-)?boards(?:\.eu)?\.greenhouse\.io/([a-z0-9_-]{2,64})", html, re.I):
        ats_k: company_catalog.SupportedAts = "greenhouse_eu" if ".eu." in m.group(0).lower() else "greenhouse"
        _add(ats_k, m.group(1))
    for m in re.finditer(r"https://boards-api(?:\.eu)?\.greenhouse\.io/v1/boards/([a-z0-9_-]{2,64})", html, re.I):
        ats_k2: company_catalog.SupportedAts = "greenhouse_eu" if ".eu." in m.group(0).lower() else "greenhouse"
        _add(ats_k2, m.group(1))
    for m in re.finditer(r"https://jobs\.ashbyhq\.com/([a-z0-9_-]{2,64})", html, re.I):
        _add("ashby", m.group(1))
    for m in re.finditer(r"https://jobs(?:\.eu)?\.lever\.co/([a-z0-9_-]{2,64})", html, re.I):
        ats_l: company_catalog.SupportedAts = "lever_eu" if ".eu." in m.group(0).lower() else "lever"
        _add(ats_l, m.group(1))
    for m in re.finditer(r"https://jobs\.smartrecruiters\.com/([a-z0-9_-]{2,64})", html, re.I):
        _add("smartrecruiters", m.group(1))
    for m in re.finditer(r"https://apply\.workable\.com/([a-z0-9_-]{2,64})", html, re.I):
        if m.group(1).lower() not in {"api", "j"}:
            _add("workable", m.group(1))
    for m in re.finditer(r"https://([a-z0-9_-]{2,64})\.recruitee\.com", html, re.I):
        _add("recruitee", m.group(1))
    for m in re.finditer(r"https://([a-z0-9_-]{2,64})\.inhire\.app", html, re.I):
        _add("inhire", m.group(1))
    for m in re.finditer(
        r"https://([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:(?:en-US|pt-BR|es-MX)/)?([a-zA-Z0-9_-]{2,80})",
        html,
        re.I,
    ):
        tenant, wd_node, site = m.group(1).lower(), m.group(2).lower(), m.group(3)
        if site.lower() in _GENERIC_PLACEHOLDER_SLUGS:
            continue
        ep = f"{PROTO}{tenant}.{wd_node}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs"
        burl = f"{PROTO}{tenant}.{wd_node}.myworkdayjobs.com/en-US/{site}"
        _add("workday", f"{tenant}-{site}".lower(), endpoint=ep, base_url=burl)
    if "jobs.deel.com/deel" in html.lower():
        _add("deel_careers", "deel", endpoint=f"{PROTO}www.deel.com/careers/", base_url=f"{PROTO}jobs.deel.com/deel")

    clean_page = cpr.safe_career_url(page_url.split("?", 1)[0].split("#", 1)[0])
    if clean_page and official_domain_matches_company(urllib.parse.urlsplit(clean_page).hostname or "", company):
        if cpr.extract_schema_org_jobpostings(html, clean_page):
            slug = re.sub(r"[^a-z0-9]+", "-", company.lower()).strip("-") or "company"
            _add("json_ld", slug, endpoint=clean_page, careers_url=clean_page)
    return targets


def _find_official_career_pages(
    company: str,
    careers_url: str | None,
    *,
    http_get: ats_adapters.HttpGetFn,
) -> list[str]:
    """Return validated HTTPS public-host official career page URLs (from hint + Bing RSS)."""
    urls: list[str] = []
    if careers_url:
        clean_hint = cpr.safe_career_url(careers_url)
        if clean_hint and official_domain_matches_company(urllib.parse.urlsplit(clean_hint).hostname or "", company):
            urls.append(clean_hint)

    search_url = f"{PROTO}www.bing.com/search?" + urllib.parse.urlencode(
        {"format": "rss", "q": f'"{company}" official careers', "count": 6}
    )
    resp = http_get(
        search_url,
        timeout=8,
        max_retries=1,
        host_policy={"www.bing.com"}.__contains__,
        allow_redirects=False,
    )
    if resp is not None and resp.status_code == 200:
        for item in _BING_ITEM_RE.findall(resp.text[:128_000])[:6]:
            lm = _BING_LINK_RE.search(item)
            if not lm:
                continue
            raw_link = html_lib.unescape(lm.group(1)).strip().split("?", 1)[0].split("#", 1)[0]
            clean = cpr.safe_career_url(raw_link)
            if not clean:
                continue
            host = (urllib.parse.urlsplit(clean).hostname or "").lower()
            if official_domain_matches_company(host, company) and clean not in urls:
                urls.append(clean)
    return urls[:3]


def relocate_rotten_entry(
    entry: company_catalog.CatalogEntry,
    *,
    existing_ids: set[str],
    http_get: ats_adapters.HttpGetFn | None = None,
    http_post: ats_adapters.HttpPostFn | None = None,
    robots_allow: Callable[[str, str], bool] | None = None,
    deadline: float | None = None,
    now: datetime | None = None,
) -> tuple[company_catalog.CatalogEntry, RelocationEvent]:
    """Verify reachability and deterministically relocate or quarantine a flagged/rotten board."""
    get_fn = http_get or _default_get
    post_fn = http_post or _default_post
    effective_robots = (
        robots_allow if robots_allow is not None else (_default_robots_allow if http_get is None else None)
    )
    now_utc = (now or datetime.now(UTC)).astimezone(UTC)
    now_iso = now_utc.isoformat()

    def _budget_expired() -> bool:
        return deadline is not None and time.monotonic() >= deadline

    def _skip_budget() -> tuple[company_catalog.CatalogEntry, RelocationEvent]:
        return company_catalog._copy_entry(entry), RelocationEvent(
            old_id=entry["id"],
            new_id=None,
            company=entry["company"],
            action="skipped_budget",
            reason="time_budget_exceeded",
            job_count=0,
        )

    current = probe_target(
        entry["ats"],
        entry["slug"],
        endpoint=entry.get("endpoint"),
        base_url=entry.get("base_url"),
        careers_url=entry.get("careers_url"),
        http_get=get_fn,
        http_post=post_fn,
        robots_allow=effective_robots,
    )
    if current["ok"]:
        updated = company_catalog.record_fetch_outcome(
            entry, http_status=200, job_count=current["job_count"], now=now_utc
        )
        return updated, RelocationEvent(
            old_id=entry["id"],
            new_id=entry["id"],
            company=entry["company"],
            action="recovered",
            reason="current_endpoint_ok",
            job_count=current["job_count"],
        )
    if current["http_status"] in (429, 999):
        updated = company_catalog.record_fetch_outcome(
            entry, http_status=current["http_status"], job_count=0, now=now_utc
        )
        return updated, RelocationEvent(
            old_id=entry["id"],
            new_id=None,
            company=entry["company"],
            action="rate_limited",
            reason=f"http_{current['http_status']}_preserved",
            job_count=0,
        )

    slug_candidates = generate_slug_candidates(entry["company"], entry["slug"])
    for cand_slug in slug_candidates[:8]:
        for provider in _RELOC_PROBE_PROVIDERS:
            if _budget_expired():
                return _skip_budget()
            cand_id = company_catalog.entry_id(provider, cand_slug)
            if cand_id == entry["id"] or cand_id in existing_ids:
                continue
            outcome = probe_target(
                provider, cand_slug, http_get=get_fn, http_post=post_fn, robots_allow=effective_robots
            )
            if outcome["ok"] and brand_matches_candidate(
                entry["company"], cand_slug, outcome["board_name"], from_official_site=False
            ):
                relocated = company_catalog.make_catalog_entry(
                    company=entry["company"],
                    ats=provider,
                    slug=cand_slug,
                    careers_url=entry.get("careers_url"),
                    category=entry["category"],
                    verified_at=now_iso,
                    last_job_count=outcome["job_count"],
                )
                relocated["last_checked_at"] = now_iso
                relocated["relocated_from"] = entry["id"]
                relocated["relocated_at"] = now_iso
                return relocated, RelocationEvent(
                    old_id=entry["id"],
                    new_id=relocated["id"],
                    company=entry["company"],
                    action="relocated",
                    reason=f"stage_a_{provider}:{cand_slug}",
                    job_count=outcome["job_count"],
                )

    if _budget_expired():
        return _skip_budget()
    for page_url in _find_official_career_pages(entry["company"], entry.get("careers_url"), http_get=get_fn):
        if _budget_expired():
            return _skip_budget()
        try:
            canonical_page, host, _ = https_target(page_url)
        except OutboundPolicyError:
            continue
        if effective_robots is not None and not effective_robots(canonical_page, host):
            continue
        resp = get_fn(canonical_page, timeout=10, max_retries=1, host_policy={host}.__contains__, allow_redirects=False)
        if resp is None or resp.status_code != 200:
            continue
        for target in extract_ats_targets_from_html(resp.text, canonical_page, entry["company"]):
            if _budget_expired():
                return _skip_budget()
            cand_id = company_catalog.entry_id(target["ats"], target["slug"])
            if cand_id == entry["id"] or cand_id in existing_ids:
                continue
            outcome = probe_target(
                target["ats"],
                target["slug"],
                endpoint=target["endpoint"],
                base_url=target["base_url"],
                careers_url=target["careers_url"] or canonical_page,
                http_get=get_fn,
                http_post=post_fn,
                robots_allow=effective_robots,
            )
            if outcome["ok"] and brand_matches_candidate(
                entry["company"], target["slug"], outcome["board_name"], from_official_site=True
            ):
                relocated = company_catalog.make_catalog_entry(
                    company=entry["company"],
                    ats=target["ats"],
                    slug=target["slug"],
                    endpoint=target["endpoint"],
                    base_url=target["base_url"],
                    careers_url=target["careers_url"] or canonical_page,
                    category=entry["category"],
                    verified_at=now_iso,
                    last_job_count=outcome["job_count"],
                )
                relocated["last_checked_at"] = now_iso
                relocated["relocated_from"] = entry["id"]
                relocated["relocated_at"] = now_iso
                return relocated, RelocationEvent(
                    old_id=entry["id"],
                    new_id=relocated["id"],
                    company=entry["company"],
                    action="relocated",
                    reason=f"stage_b_{target['ats']}:{target['slug']}",
                    job_count=outcome["job_count"],
                )

    quarantined = company_catalog._copy_entry(entry)
    quarantined["status"] = "quarantined"
    quarantined["needs_relocation"] = False
    quarantined["last_checked_at"] = now_iso
    quarantined["last_http_status"] = current["http_status"]
    quarantined["next_recheck_at"] = (now_utc + timedelta(days=QUARANTINE_RECHECK_DAYS)).isoformat()
    return quarantined, RelocationEvent(
        old_id=entry["id"],
        new_id=None,
        company=entry["company"],
        action="quarantined",
        reason=f"unrecoverable_{current['error'] or current['http_status']}",
        job_count=0,
    )


def save_health_report(report: HealthSweepReport, path: Path | None = None) -> None:
    target = path if path is not None else HEALTH_REPORT_PATH
    if target.is_symlink() or target.parent.is_symlink() or (target.parent.exists() and not target.parent.is_dir()):
        raise ValueError("Unsafe health report path")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = Path(fh.name)
            json.dump(report, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp_path, target)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def _due_for_sweep(entry: company_catalog.CatalogEntry, now_utc: datetime, *, check_all_active: bool) -> bool:
    if entry["needs_relocation"]:
        return True
    if entry["status"] == "quarantined":
        recheck = entry.get("next_recheck_at")
        if recheck:
            try:
                return datetime.fromisoformat(recheck).astimezone(UTC) <= now_utc
            except ValueError:
                return True
        return True
    if check_all_active:
        last_chk = entry.get("last_checked_at")
        if not last_chk:
            return True
        try:
            return (now_utc - datetime.fromisoformat(last_chk).astimezone(UTC)) >= timedelta(days=7)
        except ValueError:
            return True
    return False


def run_health_and_relocation_sweep(
    catalog_path: Path | None = None,
    report_path: Path | None = None,
    *,
    max_relocations: int = MAX_RELOCATIONS_PER_RUN,
    max_seconds: int = 300,
    check_all_active: bool = False,
    http_get: ats_adapters.HttpGetFn | None = None,
    http_post: ats_adapters.HttpPostFn | None = None,
    robots_allow: Callable[[str, str], bool] | None = None,
    now: datetime | None = None,
    write_if_idle: bool = True,
) -> HealthSweepReport:
    """Check flagged/due catalog boards, relocate broken endpoints safely, and save report."""
    get_fn = http_get or _default_get
    post_fn = http_post or _default_post
    effective_robots = (
        robots_allow if robots_allow is not None else (_default_robots_allow if http_get is None else None)
    )
    now_utc = (now or datetime.now(UTC)).astimezone(UTC)
    target_cat = catalog_path if catalog_path is not None else company_catalog.CATALOG_PATH

    entries = company_catalog.load_unified_entries(
        catalog_path=target_cat,
        include_quarantined=True,
    )
    by_id: dict[str, company_catalog.CatalogEntry] = {e["id"]: company_catalog._copy_entry(e) for e in entries}
    existing_ids: set[str] = set(by_id.keys())

    due: list[company_catalog.CatalogEntry] = [
        e for e in entries if _due_for_sweep(e, now_utc, check_all_active=check_all_active)
    ]

    events: list[RelocationEvent] = []
    recovered = relocated = quarantined = rate_limited = skipped = checked = 0
    started = time.monotonic()
    deadline = started + max(1, int(max_seconds))

    for entry in due:
        if len(events) >= max_relocations or time.monotonic() >= deadline:
            skipped += 1
            continue
        checked += 1
        if check_all_active and not entry["needs_relocation"] and entry["status"] == "active":
            probe = probe_target(
                entry["ats"],
                entry["slug"],
                endpoint=entry.get("endpoint"),
                base_url=entry.get("base_url"),
                careers_url=entry.get("careers_url"),
                http_get=get_fn,
                http_post=post_fn,
                robots_allow=effective_robots,
            )
            updated = company_catalog.record_fetch_outcome(
                entry, http_status=probe["http_status"], job_count=probe["job_count"], error=probe["error"], now=now_utc
            )
            by_id[entry["id"]] = updated
            if not updated["needs_relocation"]:
                if probe["http_status"] in (429, 999):
                    rate_limited += 1
                elif probe["ok"]:
                    recovered += 1
                continue

        new_entry, ev = relocate_rotten_entry(
            entry,
            existing_ids=existing_ids,
            http_get=get_fn,
            http_post=post_fn,
            robots_allow=effective_robots,
            deadline=deadline,
            now=now_utc,
        )
        if ev["action"] == "skipped_budget":
            by_id[entry["id"]] = new_entry
            skipped += 1
            continue
        events.append(ev)
        if ev["action"] == "relocated" and new_entry["id"] != entry["id"]:
            by_id.pop(entry["id"], None)
            by_id[new_entry["id"]] = new_entry
            existing_ids.add(new_entry["id"])
            relocated += 1
        else:
            by_id[entry["id"]] = new_entry
            if ev["action"] == "recovered":
                recovered += 1
            elif ev["action"] == "quarantined":
                quarantined += 1
            elif ev["action"] == "rate_limited":
                rate_limited += 1

    final_entries = sorted(by_id.values(), key=lambda e: e["id"])
    if checked > 0 or not target_cat.exists():
        company_catalog.save_catalog(final_entries, path=target_cat, now=now_utc)

    active_count = sum(1 for e in final_entries if e["status"] == "active")
    total_quarantined = sum(1 for e in final_entries if e["status"] == "quarantined")

    report = HealthSweepReport(
        schema_version=1,
        checked_at=now_utc.isoformat(),
        checked_count=checked,
        recovered_count=recovered,
        relocated_count=relocated,
        quarantined_count=quarantined,
        rate_limited_count=rate_limited,
        skipped_budget_count=skipped,
        active_count=active_count,
        total_quarantined=total_quarantined,
        events=events[:100],
    )
    if checked > 0 or write_if_idle:
        save_health_report(report, path=report_path)
    return report


def format_health_markdown(report: HealthSweepReport, *, locale: str = "en-US") -> list[str]:
    """Format localized health & self-healing summary lines for weekly_audit_report.md."""
    labels = BOARD_HEALTH_LABELS.get(locale, BOARD_HEALTH_LABELS["en-US"])
    lines: list[str] = [
        f"\n## {labels['heading']}",
        f"- {labels['active'].format(count=report['active_count'])}",
        f"- {labels['checked'].format(count=report['checked_count'])}",
        f"- {labels['recovered'].format(count=report['recovered_count'])}",
        f"- {labels['relocated'].format(count=report['relocated_count'])}",
        f"- {labels['rate_limited'].format(count=report['rate_limited_count'])}",
        f"- {labels['quarantined'].format(count=report['total_quarantined'])}",
        f"\n### {labels['events_heading']}",
    ]
    event_rows = [ev for ev in report["events"][:20] if ev["action"] in ("relocated", "quarantined")]
    if event_rows:
        for ev in event_rows:
            target = ev["new_id"] or "QUARANTINED (30d)"
            lines.append(f"- **{ev['company']}:** `{ev['old_id']}` -> `{target}` (`{ev['reason']}`)")
    else:
        lines.append(f"- {labels['no_events']}")
    return lines


def format_health_telegram(report: HealthSweepReport, *, locale: str = "en-US") -> str:
    """Return a concise localized Telegram line summarizing catalog board health."""
    labels = BOARD_HEALTH_LABELS.get(locale, BOARD_HEALTH_LABELS["en-US"])
    return labels["telegram_line"].format(
        active=report["active_count"],
        relocated=report["relocated_count"],
        quarantined=report["total_quarantined"],
    )
