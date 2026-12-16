"""Unified typed ATS and structured career-page adapters using pinned HTTPS transport."""

from __future__ import annotations

import html as html_lib
import re
import urllib.parse
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Protocol, TypedDict

from bs4 import BeautifulSoup

import career_pages_registry as cpr
import company_catalog
import config as cfg
from outbound_https import OutboundPolicyError, https_target

PROTO = "https://"


class HttpResponse(Protocol):
    status_code: int

    @property
    def text(self) -> str: ...

    def json(self) -> Any: ...


HttpGetFn = Callable[..., HttpResponse | None]
HttpPostFn = Callable[..., HttpResponse | None]


class NormalizedJob(TypedDict):
    source: str
    company: str
    title: str
    location: str
    url: str
    description: str
    published_dt: datetime | None


class FetchResult(TypedDict):
    jobs: list[NormalizedJob]
    http_status: int | None
    error: str | None


_AMAZON_REGION_CODES: dict[str, str] = {
    "brazil": "BRA",
    "brasil": "BRA",
    "united states": "USA",
    "usa": "USA",
    "us": "USA",
    "canada": "CAN",
    "united kingdom": "GBR",
    "uk": "GBR",
    "germany": "DEU",
    "deutschland": "DEU",
    "france": "FRA",
    "spain": "ESP",
    "mexico": "MEX",
    "méxico": "MEX",
    "india": "IND",
    "australia": "AUS",
    "argentina": "ARG",
    "colombia": "COL",
    "chile": "CHL",
    "portugal": "PRT",
    "ireland": "IRL",
    "netherlands": "NLD",
    "poland": "POL",
}

_SIGMA_LOC_RE = re.compile(r"<loc>(https://career\.sigma\.software/vacancy/[^<\s]+)</loc>", re.I)
_SIGMA_SKIP_STEMS = (
    "intern",
    "trainee",
    "junior",
    "recruiter",
    "hr-",
    "accountant",
    "copywriter",
    "marketing",
)


def amazon_country_code(target_region: object) -> str | None:
    if not isinstance(target_region, str):
        return None
    norm = " ".join(target_region.casefold().split())
    return _AMAZON_REGION_CODES.get(norm)


def clean_html_text(raw: object) -> str:
    if not isinstance(raw, str) or not raw:
        return ""
    txt = html_lib.unescape(raw)
    txt = re.sub(r"<[^>]+>", " ", txt)
    return re.sub(r"\s+", " ", txt).strip()


def _parse_iso_dt(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    val = raw.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(val)
    except ValueError:
        for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d"):
            try:
                normalized = re.sub(r"\s+", " ", raw.strip())
                return datetime.strptime(normalized, fmt).replace(tzinfo=UTC)
            except ValueError:
                continue
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _title_matches_focus(title: str) -> bool:
    if not cfg.TITLE_KEYWORDS:
        return True
    return cfg.title_rejection_reason(title) is None


def _safe_resp_json(resp: HttpResponse) -> Any:
    try:
        return resp.json()
    except (ValueError, TypeError):
        return None


def fetch_greenhouse_board(
    slug: str,
    company: str,
    *,
    eu: bool = False,
    http_get: HttpGetFn,
) -> FetchResult:
    host = "boards-api.eu.greenhouse.io" if eu else "boards-api.greenhouse.io"
    ats_name = "greenhouse_eu" if eu else "greenhouse"
    source = "Greenhouse EU" if eu else "Greenhouse"
    url = f"{PROTO}{host}/v1/boards/{urllib.parse.quote(slug)}/jobs?content=true"
    try:
        resp = http_get(url, timeout=15, ats=ats_name, allow_redirects=False)
        if resp is None:
            return FetchResult(jobs=[], http_status=None, error="no_response")
        if resp.status_code != 200:
            return FetchResult(jobs=[], http_status=resp.status_code, error=f"http_{resp.status_code}")
        data = _safe_resp_json(resp)
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            return FetchResult(jobs=[], http_status=200, error="invalid_json")
        out: list[NormalizedJob] = []
        for it in data["jobs"]:
            if not isinstance(it, dict):
                continue
            loc_obj = it.get("location")
            loc_name = str(loc_obj.get("name", "")) if isinstance(loc_obj, dict) else ""
            out.append(
                NormalizedJob(
                    source=source,
                    company=company,
                    title=str(it.get("title") or ""),
                    location=loc_name,
                    url=str(it.get("absolute_url") or ""),
                    description=clean_html_text(it.get("content") or ""),
                    published_dt=_parse_iso_dt(it.get("updated_at")),
                )
            )
        return FetchResult(jobs=out, http_status=200, error=None)
    except Exception as exc:
        return FetchResult(jobs=[], http_status=None, error=type(exc).__name__)


def fetch_lever_board(
    slug: str,
    company: str,
    *,
    eu: bool = False,
    http_get: HttpGetFn,
) -> FetchResult:
    host = "api.eu.lever.co" if eu else "api.lever.co"
    ats_name = "lever_eu" if eu else "lever"
    source = "Lever EU" if eu else "Lever"
    url = f"{PROTO}{host}/v0/postings/{urllib.parse.quote(slug)}?mode=json"
    try:
        resp = http_get(url, timeout=15, ats=ats_name, allow_redirects=False)
        if resp is None:
            return FetchResult(jobs=[], http_status=None, error="no_response")
        if resp.status_code != 200:
            return FetchResult(jobs=[], http_status=resp.status_code, error=f"http_{resp.status_code}")
        data = _safe_resp_json(resp)
        if not isinstance(data, list):
            return FetchResult(jobs=[], http_status=200, error="invalid_json")
        out: list[NormalizedJob] = []
        for it in data:
            if not isinstance(it, dict):
                continue
            cats = it.get("categories")
            loc = str(cats.get("location", "")) if isinstance(cats, dict) else ""
            desc = clean_html_text(it.get("descriptionPlain") or it.get("description") or "")
            lists_raw = it.get("lists")
            extra = (
                " ".join(clean_html_text(x.get("content") or "") for x in lists_raw if isinstance(x, dict))
                if isinstance(lists_raw, list)
                else ""
            )
            ms = it.get("createdAt")
            dt = datetime.fromtimestamp(float(ms) / 1000.0, tz=UTC) if isinstance(ms, int | float) else None
            out.append(
                NormalizedJob(
                    source=source,
                    company=company,
                    title=str(it.get("text") or ""),
                    location=loc,
                    url=str(it.get("hostedUrl") or ""),
                    description=f"{desc} {extra}".strip(),
                    published_dt=dt,
                )
            )
        return FetchResult(jobs=out, http_status=200, error=None)
    except Exception as exc:
        return FetchResult(jobs=[], http_status=None, error=type(exc).__name__)


def fetch_ashby_board(slug: str, company: str, *, http_get: HttpGetFn) -> FetchResult:
    url = f"{PROTO}api.ashbyhq.com/posting-api/job-board/{urllib.parse.quote(slug)}"
    try:
        resp = http_get(url, timeout=15, ats="ashby", allow_redirects=False)
        if resp is None:
            return FetchResult(jobs=[], http_status=None, error="no_response")
        if resp.status_code != 200:
            return FetchResult(jobs=[], http_status=resp.status_code, error=f"http_{resp.status_code}")
        data = _safe_resp_json(resp)
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            return FetchResult(jobs=[], http_status=200, error="invalid_json")
        out: list[NormalizedJob] = []
        for it in data["jobs"]:
            if not isinstance(it, dict):
                continue
            raw_loc = str(it.get("location") or "")
            loc = f"Remote - {raw_loc}".strip(" -") if it.get("isRemote") else raw_loc
            desc = clean_html_text(it.get("descriptionPlain") or it.get("descriptionHtml") or "")
            out.append(
                NormalizedJob(
                    source="Ashby",
                    company=company,
                    title=str(it.get("title") or ""),
                    location=loc,
                    url=str(it.get("jobUrl") or ""),
                    description=desc,
                    published_dt=_parse_iso_dt(it.get("publishedAt")),
                )
            )
        return FetchResult(jobs=out, http_status=200, error=None)
    except Exception as exc:
        return FetchResult(jobs=[], http_status=None, error=type(exc).__name__)


def fetch_smartrecruiters_board(slug: str, company: str, *, http_get: HttpGetFn) -> FetchResult:
    base = f"{PROTO}api.smartrecruiters.com/v1/companies/{urllib.parse.quote(slug)}/postings"
    try:
        resp = http_get(f"{base}?limit=100", timeout=15, ats="smartrecruiters", allow_redirects=False)
        if resp is None:
            return FetchResult(jobs=[], http_status=None, error="no_response")
        if resp.status_code != 200:
            return FetchResult(jobs=[], http_status=resp.status_code, error=f"http_{resp.status_code}")
        data = _safe_resp_json(resp)
        items = data.get("content") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return FetchResult(jobs=[], http_status=200, error="invalid_json")

        out: list[NormalizedJob] = []
        detail_fetches = 0
        for it in items:
            if not isinstance(it, dict):
                continue
            title = str(it.get("name") or "")
            pid = str(it.get("id") or "")
            raw_lo = it.get("location")
            lo: dict[str, Any] = raw_lo if isinstance(raw_lo, dict) else {}
            city_country = f"{lo.get('city', '')} {lo.get('country', '')}".strip()
            loc = ("Remote " + city_country).strip() if lo.get("remote") else city_country
            desc = f"{title} {loc}".strip()
            if pid and _title_matches_focus(title) and detail_fetches < 10:
                detail_fetches += 1
                dr = http_get(
                    f"{base}/{urllib.parse.quote(pid)}",
                    timeout=10,
                    max_retries=1,
                    ats="smartrecruiters",
                    allow_redirects=False,
                )
                if dr is not None and dr.status_code == 200:
                    djson = _safe_resp_json(dr)
                    if isinstance(djson, dict):
                        secs = (djson.get("jobAd") or {}).get("sections") or {}
                        if isinstance(secs, dict):
                            parts = [
                                clean_html_text((secs.get(k) or {}).get("text") or "")
                                for k in (
                                    "jobDescription",
                                    "qualifications",
                                    "additionalInformation",
                                    "companyDescription",
                                )
                                if isinstance(secs.get(k), dict)
                            ]
                            joined = " ".join(p for p in parts if p)
                            if joined:
                                desc = joined
            out.append(
                NormalizedJob(
                    source="SmartRecruiters",
                    company=company,
                    title=title,
                    location=loc,
                    url=f"{PROTO}jobs.smartrecruiters.com/{urllib.parse.quote(slug)}/{urllib.parse.quote(pid)}",
                    description=desc,
                    published_dt=_parse_iso_dt(it.get("releasedDate")),
                )
            )
        return FetchResult(jobs=out, http_status=200, error=None)
    except Exception as exc:
        return FetchResult(jobs=[], http_status=None, error=type(exc).__name__)


def _workable_location_str(raw: Mapping[str, Any]) -> str:
    raw_lo = raw.get("location")
    lo: dict[str, Any] = raw_lo if isinstance(raw_lo, dict) else {}
    parts = [str(lo.get(k) or "").strip() for k in ("city", "region", "country")]
    label = ", ".join(p for p in parts if p)
    if raw.get("remote"):
        return f"Remote - {label}".strip(" -") if label else "Remote - Worldwide"
    return label


def fetch_workable_board(
    slug: str,
    company: str,
    *,
    http_post: HttpPostFn,
    http_get: HttpGetFn,
) -> FetchResult:
    v3_url = f"{PROTO}apply.workable.com/api/v3/accounts/{urllib.parse.quote(slug)}/jobs"
    payload = {"query": "", "location": [], "department": [], "worktype": [], "remote": []}
    try:
        resp = http_post(
            v3_url,
            json_body=payload,
            headers={"Content-Type": "application/json"},
            timeout=15,
            ats="workable",
            allow_redirects=False,
        )
        if resp is None:
            return FetchResult(jobs=[], http_status=None, error="no_response")
        if resp.status_code != 200:
            return FetchResult(jobs=[], http_status=resp.status_code, error=f"http_{resp.status_code}")
        data = _safe_resp_json(resp)
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list):
            return FetchResult(jobs=[], http_status=200, error="invalid_json")

        out: list[NormalizedJob] = []
        detail_fetches = 0
        for it in results:
            if not isinstance(it, dict):
                continue
            title = str(it.get("title") or "").strip()
            shortcode = str(it.get("shortcode") or "").strip()
            if not title or not shortcode:
                continue
            loc = _workable_location_str(it)
            desc = f"{title} {loc}".strip()
            if _title_matches_focus(title) and detail_fetches < 15:
                detail_fetches += 1
                q_slug, q_sc = urllib.parse.quote(slug), urllib.parse.quote(shortcode)
                v2_url = f"{PROTO}apply.workable.com/api/v2/accounts/{q_slug}/jobs/{q_sc}"
                dr = http_get(v2_url, timeout=10, max_retries=1, ats="workable", allow_redirects=False)
                if dr is not None and dr.status_code == 200:
                    dj = _safe_resp_json(dr)
                    if isinstance(dj, dict):
                        parts = [clean_html_text(dj.get(k) or "") for k in ("description", "requirements", "benefits")]
                        joined = " ".join(p for p in parts if p)
                        if joined:
                            desc = joined
            out.append(
                NormalizedJob(
                    source="Workable",
                    company=company,
                    title=title,
                    location=loc,
                    url=f"{PROTO}apply.workable.com/{urllib.parse.quote(slug)}/j/{urllib.parse.quote(shortcode)}/",
                    description=desc,
                    published_dt=_parse_iso_dt(it.get("published")),
                )
            )
        return FetchResult(jobs=out, http_status=200, error=None)
    except Exception as exc:
        return FetchResult(jobs=[], http_status=None, error=type(exc).__name__)


def fetch_recruitee_board(slug: str, company: str, *, http_get: HttpGetFn) -> FetchResult:
    url = f"{PROTO}{urllib.parse.quote(slug)}.recruitee.com/api/offers/"
    try:
        resp = http_get(url, timeout=15, ats="recruitee", allow_redirects=False)
        if resp is None:
            return FetchResult(jobs=[], http_status=None, error="no_response")
        if resp.status_code != 200:
            return FetchResult(jobs=[], http_status=resp.status_code, error=f"http_{resp.status_code}")
        data = _safe_resp_json(resp)
        offers = data.get("offers") if isinstance(data, dict) else None
        if not isinstance(offers, list):
            return FetchResult(jobs=[], http_status=200, error="invalid_json")
        out: list[NormalizedJob] = []
        for it in offers:
            if not isinstance(it, dict):
                continue
            title = str(it.get("title") or "").strip()
            raw_loc = str(it.get("location") or "").strip()
            loc = f"Remote - {raw_loc}".strip(" -") if it.get("remote") else raw_loc
            desc_parts = [
                clean_html_text(it.get("description") or ""),
                clean_html_text(it.get("requirements") or ""),
            ]
            out.append(
                NormalizedJob(
                    source="Recruitee",
                    company=company,
                    title=title,
                    location=loc or ("Remote" if it.get("remote") else ""),
                    url=str(it.get("careers_url") or it.get("url") or ""),
                    description=" ".join(p for p in desc_parts if p).strip(),
                    published_dt=_parse_iso_dt(it.get("created_at") or it.get("published_at")),
                )
            )
        return FetchResult(jobs=out, http_status=200, error=None)
    except Exception as exc:
        return FetchResult(jobs=[], http_status=None, error=type(exc).__name__)


def fetch_inhire_board(slug: str, company: str, *, http_get: HttpGetFn) -> FetchResult:
    list_url = f"{PROTO}api.inhire.app/job-posts/public/pages"
    headers = {"x-tenant": slug, "Accept": "application/json"}
    try:
        resp = http_get(list_url, headers=headers, timeout=15, ats="inhire", allow_redirects=False)
        if resp is None:
            return FetchResult(jobs=[], http_status=None, error="no_response")
        if resp.status_code != 200:
            return FetchResult(jobs=[], http_status=resp.status_code, error=f"http_{resp.status_code}")
        data = _safe_resp_json(resp)
        items = (data.get("jobsPage") if isinstance(data, dict) else None) or []
        if not isinstance(items, list):
            return FetchResult(jobs=[], http_status=200, error="invalid_json")

        tenant_name = str(data.get("tenantName") or company) if isinstance(data, dict) else company
        out: list[NormalizedJob] = []
        detail_fetches = 0
        for it in items:
            if not isinstance(it, dict):
                continue
            title = str(it.get("displayName") or it.get("name") or "").strip()
            jid = str(it.get("jobId") or "").strip()
            if not title or not jid:
                continue
            wp = str(it.get("workplaceType") or "").strip()
            raw_loc = str(it.get("location") or "").strip()
            loc_str = f"{wp} - {raw_loc}".strip(" -") if wp else raw_loc
            if loc_str.lower().endswith("br"):
                loc_str = f"{loc_str[:-2].strip(' -')} - Brazil".strip(" -")
            desc = f"{title} {loc_str}".strip()
            pub_dt = _parse_iso_dt(it.get("lastPublishedAt") or it.get("publishedAt"))
            if _title_matches_focus(title) and detail_fetches < 10:
                detail_fetches += 1
                dr = http_get(
                    f"{list_url}/{urllib.parse.quote(jid)}",
                    headers=headers,
                    timeout=10,
                    max_retries=1,
                    ats="inhire",
                    allow_redirects=False,
                )
                if dr is not None and dr.status_code == 200:
                    dj = _safe_resp_json(dr)
                    if isinstance(dj, dict):
                        rich = clean_html_text(dj.get("description") or "")
                        if rich:
                            desc = rich
                        pub_dt = pub_dt or _parse_iso_dt(dj.get("lastPublishedAt") or dj.get("publishedAt"))
            out.append(
                NormalizedJob(
                    source="InHire",
                    company=tenant_name or company,
                    title=title,
                    location=loc_str,
                    url=f"{PROTO}{urllib.parse.quote(slug)}.inhire.app/vagas/{urllib.parse.quote(jid)}",
                    description=desc,
                    published_dt=pub_dt,
                )
            )
        return FetchResult(jobs=out, http_status=200, error=None)
    except Exception as exc:
        return FetchResult(jobs=[], http_status=None, error=type(exc).__name__)


def _workday_search_terms() -> tuple[str, ...]:
    if cfg.TITLE_KEYWORDS:
        cleaned = [term.replace('"', "").strip() for term in cfg.TITLE_KEYWORDS[:3] if term.strip()]
        if cleaned:
            return tuple(cleaned)
    return ("Support Engineer", "Solutions Engineer", "Security Engineer")


def fetch_workday_board(
    entry: company_catalog.CatalogEntry,
    *,
    http_post: HttpPostFn,
    http_get: HttpGetFn,
) -> FetchResult:
    endpoint = entry.get("endpoint") or ""
    base = (entry.get("base_url") or "").rstrip("/")
    company = entry["company"]
    try:
        endpoint, host, _ = https_target(endpoint)
    except OutboundPolicyError:
        return FetchResult(jobs=[], http_status=None, error="unsafe_endpoint")
    origin = f"https://{host}"
    referer = base or origin
    host_policy = {host}.__contains__
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Origin": origin,
        "Referer": referer,
    }
    by_ext: dict[str, dict[str, Any]] = {}
    last_status: int | None = None
    any_ok = False
    for search_text in _workday_search_terms():
        payload = {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": search_text}
        resp = http_post(
            endpoint,
            json_body=payload,
            headers=headers,
            timeout=15,
            host_policy=host_policy,
            allow_redirects=False,
        )
        if resp is None:
            continue
        last_status = resp.status_code
        if resp.status_code in (429, 999):
            return FetchResult(jobs=[], http_status=resp.status_code, error=f"http_{resp.status_code}")
        if resp.status_code != 200:
            if not any_ok:
                return FetchResult(jobs=[], http_status=resp.status_code, error=f"http_{resp.status_code}")
            break
        any_ok = True
        data = _safe_resp_json(resp)
        postings = data.get("jobPostings") if isinstance(data, dict) else None
        if isinstance(postings, list):
            for it in postings:
                if isinstance(it, dict) and it.get("externalPath"):
                    by_ext.setdefault(str(it["externalPath"]), it)

    if not any_ok:
        return FetchResult(jobs=[], http_status=last_status, error="no_response")

    out: list[NormalizedJob] = []
    detail_fetches = 0
    detail_base = endpoint.removesuffix("/jobs")
    for ext, it in by_ext.items():
        title = str(it.get("title") or "").strip()
        loc = str(it.get("locationsText") or "").strip()
        desc = f"{title} {loc}".strip()
        pub_dt: datetime | None = None
        if _title_matches_focus(title) and detail_fetches < 10 and ext.startswith("/"):
            detail_fetches += 1
            dr = http_get(
                detail_base + ext,
                headers={"Accept": "application/json", "Referer": referer},
                timeout=10,
                max_retries=1,
                host_policy=host_policy,
                allow_redirects=False,
            )
            if dr is not None and dr.status_code == 200:
                dj = _safe_resp_json(dr)
                info = dj.get("jobPostingInfo") if isinstance(dj, dict) else None
                if isinstance(info, dict):
                    rich = clean_html_text(info.get("jobDescription") or "")
                    if rich:
                        desc = rich
                    pub_dt = _parse_iso_dt(info.get("startDate"))
        job_url = (base + ext) if base else (origin + ext)
        out.append(
            NormalizedJob(
                source="Workday",
                company=company,
                title=title,
                location=loc,
                url=job_url,
                description=desc,
                published_dt=pub_dt,
            )
        )
    return FetchResult(jobs=out, http_status=200, error=None)


def _extract_rsc_readable_text(rsc_text: str) -> str:
    """Extract clean natural-language paragraphs from a Next.js RSC stream."""
    chunks: list[str] = []
    for m in re.finditer(r'"([^"\\]{45,}|(?:\\.|[^"\\]){45,})"', rsc_text[:120_000]):
        seg = m.group(1)
        if seg.startswith(("/_next/", "http://", "https://", "crash-reporter")):
            continue
        unescaped = seg.replace('\\"', '"').replace("\\n", " ").replace("\\/", "/")
        cleaned = clean_html_text(unescaped)
        if len(cleaned) >= 45 and " " in cleaned and "function(" not in cleaned and "{" not in cleaned[:20]:
            if cleaned not in chunks:
                chunks.append(cleaned)
    for m in re.finditer(r"\bT[0-9a-f]+,([^\n]{60,8000})", rsc_text[:120_000]):
        cleaned = clean_html_text(m.group(1))
        if len(cleaned) >= 50 and cleaned not in chunks:
            chunks.append(cleaned)
    return " ".join(chunks)[:12_000]


def fetch_deel_careers(entry: company_catalog.CatalogEntry, *, http_get: HttpGetFn) -> FetchResult:
    url = entry.get("endpoint") or f"{PROTO}www.deel.com/careers/"
    company = entry["company"] or "Deel"
    try:
        resp = http_get(url, timeout=15, ats="deel_careers", same_origin=True)
        if resp is None:
            return FetchResult(jobs=[], http_status=None, error="no_response")
        if resp.status_code != 200:
            return FetchResult(jobs=[], http_status=resp.status_code, error=f"http_{resp.status_code}")

        text = resp.text
        marker_pat = re.compile(
            r'\\"external_link\\":\\"(https://jobs\.deel\.com/deel/job-details/([a-f0-9-]+)/application)\\"'
        )
        seen_uuids: set[str] = set()
        parsed_rows: list[dict[str, Any]] = []
        for m in marker_pat.finditer(text):
            uuid = m.group(2)
            if uuid in seen_uuids:
                continue
            seen_uuids.add(uuid)
            window = text[max(0, m.start() - 1200) : min(len(text), m.end() + 1200)]
            title_m = re.findall(r'\\"title\\":\\"([^"\\]{3,160})\\"', window)
            if not title_m:
                continue
            title = html_lib.unescape(title_m[-1]).encode("utf-8", "ignore").decode("utf-8")
            loc_m = re.search(r'\\"location_name\\":\\"([^"\\]*)\\"', window)
            locs_m = re.findall(r'\\"location\\":\\"([^"\\]{2,80})\\"', window)
            dept_m = re.search(r'\\"department_name\\":\\"([^"\\]*)\\"', window)
            comp_m = re.search(r'\\"compensation_tier_summary\\":\\"([^"\\]*)\\"', window)
            pub_m = re.search(r'\\"ashby_published_date\\":\\"([^"\\]+)\\"', window)
            loc_parts = list(dict.fromkeys([*([loc_m.group(1)] if loc_m and loc_m.group(1) else []), *locs_m]))
            loc_str = ", ".join(loc_parts)
            loc_str = f"Remote - {loc_str}".strip(" -") if loc_str else "Remote"
            comp_str = (comp_m.group(1).replace("$$", "$") if comp_m else "").strip()
            dept_str = (dept_m.group(1) if dept_m else "").strip()
            parsed_rows.append({
                "uuid": uuid,
                "title": title,
                "url": m.group(1),
                "location": loc_str,
                "base_desc": f"{title} {dept_str} {comp_str} {loc_str}".strip(),
                "published_dt": _parse_iso_dt(pub_m.group(1)) if pub_m else None,
            })

        out: list[NormalizedJob] = []
        detail_fetches = 0
        for row in parsed_rows:
            desc = str(row["base_desc"])
            if _title_matches_focus(str(row["title"])) and detail_fetches < 12:
                detail_fetches += 1
                dr = http_get(
                    f"{PROTO}jobs.deel.com/deel/job-details/{row['uuid']}",
                    headers={"RSC": "1"},
                    timeout=10,
                    max_retries=1,
                    ats="deel_careers",
                    allow_redirects=False,
                )
                if dr is not None and dr.status_code == 200:
                    extracted = _extract_rsc_readable_text(dr.text)
                    if extracted:
                        desc = f"{desc} {extracted}".strip()
            out.append(
                NormalizedJob(
                    source="Deel Careers",
                    company=company,
                    title=str(row["title"]),
                    location=str(row["location"]),
                    url=str(row["url"]),
                    description=desc,
                    published_dt=row["published_dt"],
                )
            )
        return FetchResult(jobs=out, http_status=200, error=None)
    except Exception as exc:
        return FetchResult(jobs=[], http_status=None, error=type(exc).__name__)


def _sigma_slug_candidate(url: str) -> bool:
    slug = url.rstrip("/").rsplit("/", 1)[-1].lower()
    if any(skip in slug for skip in _SIGMA_SKIP_STEMS):
        return False
    if cfg.TITLE_KEYWORDS:
        words = [w for k in cfg.TITLE_KEYWORDS for w in re.split(r"[^a-z0-9]+", k.lower()) if len(w) >= 3]
        if words and not any(w in slug for w in words):
            return False
    return True


def fetch_sigma_software(entry: company_catalog.CatalogEntry, *, http_get: HttpGetFn) -> FetchResult:
    sitemap_url = entry.get("endpoint") or f"{PROTO}career.sigma.software/vacancy-sitemap.xml"
    company = entry["company"] or "Sigma Software"
    try:
        resp = http_get(sitemap_url, timeout=15, ats="sigma_sitemap", allow_redirects=False)
        if resp is None:
            return FetchResult(jobs=[], http_status=None, error="no_response")
        if resp.status_code != 200:
            return FetchResult(jobs=[], http_status=resp.status_code, error=f"http_{resp.status_code}")

        urls = list(dict.fromkeys(_SIGMA_LOC_RE.findall(resp.text)))
        candidates = [u for u in urls if _sigma_slug_candidate(u)][:20]
        if not candidates and urls:
            candidates = urls[:10]

        out: list[NormalizedJob] = []
        for vurl in candidates:
            vr = http_get(vurl, timeout=12, max_retries=1, ats="sigma_sitemap", allow_redirects=False)
            if vr is None or vr.status_code != 200:
                continue
            soup = BeautifulSoup(vr.text, "html.parser")
            h1 = soup.find("h1")
            title = clean_html_text(h1.get_text(" ")) if h1 else ""
            if not title:
                continue
            tags_el = soup.select_one(".vacancy-card-new__tags, [class*='tags']")
            tags_txt = clean_html_text(tags_el.get_text(" | ")) if tags_el else ""
            loc = "Remote - Global" if "remote" in tags_txt.lower() else (tags_txt or "Career Page")
            main_el = soup.find("article") or soup.find("main") or soup.body
            body_txt = clean_html_text(main_el.get_text(" "))[:8000] if main_el else title
            if (
                not any(g in body_txt.lower() for g in ("worldwide", "anywhere"))
                and "remote" in loc.lower()
            ):
                loc = "Remote - Worldwide (Sigma Software)"
            out.append(
                NormalizedJob(
                    source="Sigma Software",
                    company=company,
                    title=title,
                    location=loc,
                    url=vurl,
                    description=f"{tags_txt} {body_txt}".strip(),
                    published_dt=None,
                )
            )
        return FetchResult(jobs=out, http_status=200, error=None)
    except Exception as exc:
        return FetchResult(jobs=[], http_status=None, error=type(exc).__name__)


def fetch_amazon_jobs(
    entry: company_catalog.CatalogEntry,
    *,
    target_region: object = None,
    http_get: HttpGetFn,
) -> FetchResult:
    base_api = entry.get("endpoint") or f"{PROTO}www.amazon.jobs/en/search.json"
    company = entry["company"] or "Amazon"
    by_key: dict[str, NormalizedJob] = {}
    last_status: int | None = None
    any_ok = False
    queries = (
        tuple(q.replace('"', "").strip() for q in cfg.TITLE_KEYWORDS[:4] if q.strip())
        if cfg.TITLE_KEYWORDS
        else ("Support Engineer", "Technical Account Manager", "Solutions", "Security Engineer")
    )
    country_code = amazon_country_code(target_region)
    try:
        for q in queries:
            params: dict[str, Any] = {"base_query": q, "result_limit": 20}
            if country_code:
                params["country"] = country_code
            url = f"{base_api}?{urllib.parse.urlencode(params)}"
            resp = http_get(url, timeout=15, ats="amazon_jobs", allow_redirects=False)
            if resp is None:
                continue
            last_status = resp.status_code
            if resp.status_code in (429, 999):
                return FetchResult(
                    jobs=list(by_key.values()), http_status=resp.status_code, error=f"http_{resp.status_code}"
                )
            if resp.status_code != 200:
                if not any_ok:
                    return FetchResult(jobs=[], http_status=resp.status_code, error=f"http_{resp.status_code}")
                continue
            any_ok = True
            data = _safe_resp_json(resp)
            jobs = data.get("jobs") if isinstance(data, dict) else None
            if not isinstance(jobs, list):
                continue
            for it in jobs:
                if not isinstance(it, dict):
                    continue
                jpath = str(it.get("job_path") or "").strip()
                jid = str(it.get("id_icims") or it.get("id") or jpath)
                if not jid or jid in by_key:
                    continue
                loc = str(it.get("normalized_location") or it.get("location") or "Worldwide").strip()
                desc = " ".join(
                    clean_html_text(it.get(k) or "")
                    for k in ("description", "basic_qualifications", "preferred_qualifications")
                ).strip()
                full_url = (
                    f"{PROTO}www.amazon.jobs{jpath}" if jpath.startswith("/") else str(it.get("url_next_step") or "")
                )
                if not full_url.startswith(PROTO):
                    continue
                by_key[jid] = NormalizedJob(
                    source="Amazon Jobs",
                    company=str(it.get("company_name") or company),
                    title=str(it.get("title") or "").strip(),
                    location=loc,
                    url=full_url,
                    description=desc,
                    published_dt=_parse_iso_dt(it.get("posted_date")),
                )
        if not any_ok:
            return FetchResult(jobs=[], http_status=last_status, error="no_response")
        return FetchResult(jobs=list(by_key.values()), http_status=200, error=None)
    except Exception as exc:
        return FetchResult(jobs=[], http_status=None, error=type(exc).__name__)


def fetch_atlassian_careers(entry: company_catalog.CatalogEntry, *, http_get: HttpGetFn) -> FetchResult:
    url = entry.get("endpoint") or f"{PROTO}www.atlassian.com/endpoint/careers/listings"
    company = entry["company"] or "Atlassian"
    try:
        resp = http_get(url, timeout=18, ats="atlassian_careers", allow_redirects=False)
        if resp is None:
            return FetchResult(jobs=[], http_status=None, error="no_response")
        if resp.status_code != 200:
            return FetchResult(jobs=[], http_status=resp.status_code, error=f"http_{resp.status_code}")
        data = _safe_resp_json(resp)
        if not isinstance(data, list):
            return FetchResult(jobs=[], http_status=200, error="invalid_json")
        out: list[NormalizedJob] = []
        for it in data:
            if not isinstance(it, dict):
                continue
            locs = it.get("locations")
            loc_str = ", ".join(str(x) for x in locs if isinstance(x, str)) if isinstance(locs, list) else ""
            portal_post = it.get("portalJobPost")
            portal_url = str(portal_post.get("portalUrl") or "") if isinstance(portal_post, dict) else ""
            job_url = portal_url or str(it.get("applyUrl") or "")
            if not job_url.startswith(PROTO):
                continue
            desc = " ".join(
                clean_html_text(it.get(k) or "") for k in ("overview", "responsibilities", "qualifications")
            ).strip()
            out.append(
                NormalizedJob(
                    source="Atlassian Careers",
                    company=company,
                    title=str(it.get("title") or "").strip(),
                    location=loc_str,
                    url=job_url,
                    description=desc,
                    published_dt=_parse_iso_dt(
                        portal_post.get("updatedDate") if isinstance(portal_post, dict) else None
                    ),
                )
            )
        return FetchResult(jobs=out, http_status=200, error=None)
    except Exception as exc:
        return FetchResult(jobs=[], http_status=None, error=type(exc).__name__)


def fetch_jsonld_career_page(
    entry: company_catalog.CatalogEntry,
    *,
    http_get: HttpGetFn,
    robots_allow: Callable[[str, str], bool] | None = None,
) -> FetchResult:
    url = entry.get("endpoint") or entry.get("careers_url") or ""
    company = entry["company"]
    clean = cpr.safe_career_url(url)
    if not clean:
        return FetchResult(jobs=[], http_status=None, error="unsafe_url")
    try:
        canonical, host, _ = https_target(clean)
    except OutboundPolicyError:
        return FetchResult(jobs=[], http_status=None, error="unsafe_url")
    if robots_allow is not None and not robots_allow(canonical, host):
        return FetchResult(jobs=[], http_status=None, error="robots_disallowed")
    try:
        resp = http_get(canonical, timeout=15, host_policy={host}.__contains__, allow_redirects=False)
        if resp is None:
            return FetchResult(jobs=[], http_status=None, error="no_response")
        if resp.status_code != 200:
            return FetchResult(jobs=[], http_status=resp.status_code, error=f"http_{resp.status_code}")
        out: list[NormalizedJob] = []
        for post in cpr.extract_schema_org_jobpostings(resp.text, canonical):
            out.append(
                NormalizedJob(
                    source="CareerPage (JSON-LD)",
                    company=post["company"] or company,
                    title=post["title"],
                    location=post["location"] or "Career Page",
                    url=post["url"],
                    description=post["description"],
                    published_dt=_parse_iso_dt(post.get("datePosted")),
                )
            )
        return FetchResult(jobs=out, http_status=200, error=None)
    except Exception as exc:
        return FetchResult(jobs=[], http_status=None, error=type(exc).__name__)


def fetch_catalog_entry(
    entry: company_catalog.CatalogEntry,
    *,
    target_region: object = None,
    http_get: HttpGetFn,
    http_post: HttpPostFn,
    robots_allow: Callable[[str, str], bool] | None = None,
) -> FetchResult:
    """Dispatch a CatalogEntry to the matching ATS/career adapter."""
    ats = entry["ats"]
    slug = entry["slug"]
    company = entry["company"]
    if ats == "greenhouse":
        return fetch_greenhouse_board(slug, company, eu=False, http_get=http_get)
    if ats == "greenhouse_eu":
        return fetch_greenhouse_board(slug, company, eu=True, http_get=http_get)
    if ats == "lever":
        return fetch_lever_board(slug, company, eu=False, http_get=http_get)
    if ats == "lever_eu":
        return fetch_lever_board(slug, company, eu=True, http_get=http_get)
    if ats == "ashby":
        return fetch_ashby_board(slug, company, http_get=http_get)
    if ats == "smartrecruiters":
        return fetch_smartrecruiters_board(slug, company, http_get=http_get)
    if ats == "workable":
        return fetch_workable_board(slug, company, http_post=http_post, http_get=http_get)
    if ats == "recruitee":
        return fetch_recruitee_board(slug, company, http_get=http_get)
    if ats == "inhire":
        return fetch_inhire_board(slug, company, http_get=http_get)
    if ats == "workday":
        return fetch_workday_board(entry, http_post=http_post, http_get=http_get)
    if ats == "deel_careers":
        return fetch_deel_careers(entry, http_get=http_get)
    if ats == "sigma_sitemap":
        return fetch_sigma_software(entry, http_get=http_get)
    if ats == "amazon_jobs":
        return fetch_amazon_jobs(entry, target_region=target_region, http_get=http_get)
    if ats == "atlassian_careers":
        return fetch_atlassian_careers(entry, http_get=http_get)
    if ats == "json_ld":
        return fetch_jsonld_career_page(entry, http_get=http_get, robots_allow=robots_allow)
    return FetchResult(jobs=[], http_status=None, error="unsupported_ats")
