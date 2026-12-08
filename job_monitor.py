import os
import re
import sys
import json
import time
import math
import random
import hashlib
import logging
import threading
import urllib.parse
import html as html_lib
from _thread import LockType
from datetime import datetime, UTC
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import requests
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as cfg
from core_setup import enforce_private_actions_guard
from outbound_https import DirectHTTPSClient, HostPolicy, OutboundPolicyError, https_target
from seen_jobs_state import retain_seen_jobs

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("job_monitor")
PROTO = "https://"


ATS_API_HOSTS = {
    "greenhouse": "boards-api.greenhouse.io",
    "lever": "api.lever.co",
    "ashby": "api.ashbyhq.com",
    "smartrecruiters": "api.smartrecruiters.com",
    "remoteok": "remoteok.com",
    "weworkremotely": "weworkremotely.com",
    "jobicy": "jobicy.com",
    "remotive": "remotive.com",
    "himalayas": "himalayas.app",
    "linkedin": "www.linkedin.com",
}
WORKDAY_HOSTS = frozenset({
    "kyndryl.wd5.myworkdayjobs.com",
    "servicenow.wd1.myworkdayjobs.com",
    "paloaltonetworks.wd1.myworkdayjobs.com",
})
_SERVICE_HOSTS = WORKDAY_HOSTS | {"api.telegram.org", "generativelanguage.googleapis.com"}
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
    return ATS_API_HOSTS.get(provider) == host


DOMAIN_DELAYS = {
    ".".join(["www", "linkedin", "com"]): (2.8, 4.8),
    "weworkremotely.com": (1.0, 1.8),
    "remoteok.com": (1.0, 1.8),
    "jobicy.com": (1.0, 1.8),
}
_DOMAIN_LOCKS: dict[str, LockType] = {}
_DOMAIN_LAST_CALL: dict[str, float] = {}
_GLOBAL_LOCK = threading.Lock()
RATE_LIMIT_STATS: Counter[str] = Counter()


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
) -> requests.Response | None:
    """Fetch public HTTPS. An ATS or custom host policy is enforced on every hop."""
    def allowed(host: str) -> bool:
        return (ats is None or is_ats_host(ats, host)) and (host_policy is None or host_policy(host))

    try:
        _, host, _ = https_target(url, allowed)
    except OutboundPolicyError:
        return None
    with _GLOBAL_LOCK:
        lock = _DOMAIN_LOCKS.setdefault(host, threading.Lock())
    min_d, max_d = DOMAIN_DELAYS.get(host, (0.25, 0.65))
    attempts = min(max_retries, 3)
    for attempt in range(attempts):
        with lock:
            now = time.monotonic()
            # Throttle jitter is not security-sensitive.
            wait = random.uniform(min_d, max_d) - (now - _DOMAIN_LAST_CALL.get(host, 0.0))  # noqa: S311
            if wait > 0:
                time.sleep(wait)
            _DOMAIN_LAST_CALL[host] = time.monotonic()
        req_headers = {}
        if ats == "linkedin":
            # Preserve the existing source behavior pending the owner's decision.
            req_headers["User-Agent"] = random.choice(cfg.USER_AGENTS)  # noqa: S311
        req_headers.update(headers or {})
        backoff = min(15.0, (2**attempt) * 4.0)
        try:
            r = _PUBLIC_CLIENT.get(
                url, headers=req_headers, timeout=timeout, host_policy=allowed,
                allow_redirects=allow_redirects, same_origin=same_origin,
            )
            if r.status_code not in (429, 999, 500, 502, 503, 504):
                return r
            if r.status_code in (429, 999):
                with _GLOBAL_LOCK:
                    RATE_LIMIT_STATS[f"{host}:{r.status_code}"] += 1
                # Preserve the existing rate-limit backoff for retries, including LinkedIn.
                backoff = min(30.0, backoff + random.uniform(1.5, 3.5))  # noqa: S311
                if attempt + 1 < attempts:
                    logger.warning("[RATE LIMIT %s] %s: waiting %.1fs", r.status_code, host, backoff)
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


def compute_job_hash(company, title):
    base_c = re.sub(r"\([^)]*\)", "", company.lower())
    clean_c = re.sub(r"(?:inc|llc|ltd|corp|corporation|sa|s\.a\.|ltda|group|brasil|brazil)\b", "", base_c)
    return hashlib.sha256(
        f"{re.sub(r'[^a-z0-9]', '', clean_c)}::{re.sub(r'[^a-z0-9]', '', title.lower())}".encode()
    ).hexdigest()


def clean_html(raw):
    if not raw:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html_lib.unescape(raw))).strip()


def is_within_max_age(dt):
    if not dt:
        return True
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return (datetime.now(UTC) - dt).days <= cfg.MAX_JOB_AGE_DAYS


def parse_salary_and_validate(text: str | None) -> tuple[bool, str]:
    if not text:
        return True, "Not disclosed"
    brl_v = []
    for m in re.findall(r"(?:R\$|BRL)\s*([0-9.,]+)", text, re.I):
        try:
            v = float(m.replace(".", "").replace(",", "."))
            v = v * 1000 if v < 100 else v
            if v >= 1000:
                brl_v.append(v)
        except ValueError:
            pass
    if brl_v:
        mx = max(brl_v)
        return (mx >= cfg.MIN_SALARY_BRL), (f"R$ {mx:,.0f}/mo" if mx >= cfg.MIN_SALARY_BRL else f"R$ {mx:,.0f}")
    usd_v = []
    for num, ks, per in re.findall(
        r"(?:US\$|\$|USD)\s*([0-9,]+)\s*(k|K)?\s*(?:/|\s*per\s*)?(year|yr|annual|month|mo|hour|hr)?", text, re.I
    ):
        try:
            v = float(num.replace(",", "")) * (1000 if ks else 1)
            pl = (per or "").lower()
            mo = (
                v * 160
                if (pl in ("hour", "hr") or v < 300)
                else (v / 12.0 if (pl in ("year", "yr", "annual") or v >= 25000) else v)
            )
            if 500 <= mo <= 25000:
                usd_v.append(mo)
        except ValueError:
            pass
    if usd_v:
        mx = max(usd_v)
        return (mx >= cfg.MIN_SALARY_USD), (f"~US$ {mx:,.0f}/mo" if mx >= cfg.MIN_SALARY_USD else f"US$ {mx:,.0f}/mo")
    return True, "Not disclosed"


def _parse_hour_token(h_str: str, ampm: str = "") -> int:
    h = int(h_str) % 24
    ap = (ampm or "").lower()
    if ap == "pm" and h < 12:
        h += 12
    elif ap == "am" and h == 12:
        h = 0
    return h


def _is_within_window(start_local: float, end_local: float) -> bool:
    s_lim, e_lim = float(cfg.ALLOWED_START_HOUR), float(cfg.ALLOWED_END_HOUR)
    if s_lim <= e_lim:
        return s_lim <= start_local and end_local <= e_lim and start_local < end_local
    # Overnight availability window (e.g., 20:00 to 05:00)
    in_s = start_local >= s_lim or start_local <= e_lim
    in_e = end_local >= s_lim or end_local <= e_lim
    return in_s and in_e


def analyze_and_validate_schedule(text: str | None) -> tuple[bool, str]:
    if not text:
        return True, "Flexible / async timezone"
    tz_offsets = getattr(
        cfg,
        "TZ_OFFSETS",
        {
            "UTC": 0,
            "GMT": 0,
            "EST": -5,
            "EDT": -4,
            "CST": -6,
            "CDT": -5,
            "MST": -7,
            "MDT": -6,
            "PST": -8,
            "PDT": -7,
            "CET": 1,
            "CEST": 2,
            "BRT": -3,
        },
    )
    tz_m = re.search(
        r"\b(EST|EDT|CST|CDT|MST|MDT|PST|PDT|CET|CEST|BST|EET|IST|JST|BRT|UTC([+-]\d{1,2})?|GMT([+-]\d{1,2})?)\b", text
    )
    if not tz_m:
        return True, "Flexible / async timezone"
    tz_tok = tz_m.group(1).upper()
    if tz_tok.startswith(("UTC+", "UTC-", "GMT+", "GMT-")):
        job_offset = float(tz_tok[3:])
    else:
        job_offset = float(tz_offsets.get(tz_tok, 0))

    shift_m = re.search(
        r"\b(\d{1,2})(?::\d{2})?\s*(am|pm)?\s*(?:-|to|–|—)\s*(\d{1,2})(?::\d{2})?\s*(am|pm)?\s*(?:EST|EDT|CST|CDT|MST|MDT|PST|PDT|CET|CEST|BST|BRT|UTC|GMT)\b",
        text,
        re.I,
    )
    if shift_m:
        h1 = _parse_hour_token(shift_m.group(1), shift_m.group(2) or "")
        h2 = _parse_hour_token(shift_m.group(3), shift_m.group(4) or "")
    else:
        h1, h2 = 9, 17

    diff = float(cfg.LOCAL_UTC_OFFSET) - job_offset
    loc_s = (h1 + diff) % 24
    loc_e = (h2 + diff) % 24
    label = f"{int(loc_s):02d}:00-{int(loc_e):02d}:00 (UTC{cfg.LOCAL_UTC_OFFSET:+d}, from {tz_tok})"
    if not _is_within_window(loc_s, loc_e):
        return False, f"Outside availability window: {label}"
    return True, label


def passes_mandatory_filters(title: str, location: str | None, description: str | None) -> tuple[bool, str]:
    tl, ll, dl = title.lower(), (location or "").lower(), (description or "").lower()
    title_reason = cfg.title_rejection_reason(title)
    if title_reason is not None:
        return False, title_reason
    if cfg.TECH_ANCHORS and not any(re.search(r"\b" + re.escape(ta) + r"\b", dl) for ta in cfg.TECH_ANCHORS):
        return False, "Missing domain technical anchors"
    strict_blocked = cfg.BLOCKED_LOCATIONS + [
        "us only",
        "usa only",
        "united states only",
        "uk only",
        "eu only",
        "emea only",
        "canada only",
        "india only",
        "apac only",
    ]
    if any(re.search(r"\b" + re.escape(bl) + r"\b", ll) for bl in strict_blocked):
        if not any(
            ok in ll for ok in ["brazil", "brasil", "latam", "latin america", "south america", "worldwide", "anywhere"]
        ):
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
    geo = any(g in f"{ll} {tl}" for g in cfg.ALLOWED_REMOTE_LOCATIONS) or (
        ll.strip() in ["remote", "remoto", "home office", "anywhere"]
        and any(g in dl[:1500] for g in cfg.ALLOWED_REMOTE_LOCATIONS)
    )
    if not geo:
        return False, "Outside allowed remote regions"
    sok, sinfo = parse_salary_and_validate(description)
    if not sok:
        return False, f"Below minimum salary: {sinfo}"
    tz_ok, tz_info = analyze_and_validate_schedule(description)
    if not tz_ok:
        return False, tz_info
    return True, sinfo


def get_full_resume_text() -> str:
    if os.path.exists("sanitized_resume.md"):
        try:
            with open("sanitized_resume.md", encoding="utf-8") as f:
                return f"{cfg.RESUME_PROFILE_TEXT}\n{f.read()}"
        except Exception:
            # Keep the configured profile when the optional local file cannot be read.
            return cfg.RESUME_PROFILE_TEXT
    return cfg.RESUME_PROFILE_TEXT


def compute_tfidf_cosine(d1, d2):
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


def check_exp(dl: str, skill: str) -> bool:
    user_years = cfg.USER_EXPERIENCE_YEARS.get(skill)
    if user_years is None:
        return False
    terms = [skill, *cfg.SKILL_SYNONYMS.get(skill, [])]
    skill_pattern = r"\b(?:" + "|".join(re.escape(term) for term in terms) + r")\b"
    years_pattern = r"\b(\d+)\+?\s*(?:years|anos)\b"
    for pattern in (
        years_pattern + r"[^.\n]{0,45}" + skill_pattern,
        skill_pattern + r"[^.\n]{0,45}" + years_pattern,
    ):
        if any(int(match.group(1)) > user_years for match in re.finditer(pattern, dl)):
            return False
    return True


def evaluate_job_fit(title, description):
    ft = f"{title}\n{description}"
    dl = ft.lower()
    idx = min(
        [
            dl.find(mk)
            for mk in ["nice to have", "preferred qualifications", "bonus points", "diferenciais"]
            if dl.find(mk) != -1
        ]
        or [len(dl)]
    )
    req_b, pref_b = dl[:idx], dl[idx:]
    tot = earned = 0.0
    matched, missing = [], []
    synonyms_map = getattr(cfg, "SKILL_SYNONYMS", {})
    for sk, bw in cfg.SKILL_WEIGHTS.items():
        terms = [sk] + synonyms_map.get(sk, [])
        pat = re.compile(r"\b(?:" + "|".join(re.escape(t) for t in terms) + r")\b")
        if pat.search(req_b):
            w = 1.0 * bw
            tot += w
            if check_exp(req_b, sk):
                earned += w
                matched.append((sk, w))
        elif pat.search(pref_b):
            w = 0.3 * bw
            tot += w
            if cfg.USER_EXPERIENCE_YEARS.get(sk) is not None:
                earned += w
                matched.append((sk, w))
    for tc in cfg.COMMON_TECH_REQUIREMENTS:
        if re.search(r"\b" + re.escape(tc) + r"\b", dl) and tc not in cfg.USER_EXPERIENCE_YEARS:
            tot += 0.6
            missing.append(tc)
    rs = (earned / max(tot, 4.0)) if tot > 0 else 0.35
    tf = min(1.0, compute_tfidf_cosine(get_full_resume_text(), ft))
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


def fetch_greenhouse(comp):
    out = []
    r = safe_get(f"{PROTO}{ATS_API_HOSTS['greenhouse']}/v1/boards/{comp}/jobs?content=true", ats="greenhouse")
    if r and r.status_code == 200:
        for it in r.json().get("jobs", []):
            dt = None
            if it.get("updated_at"):
                try:
                    dt = datetime.fromisoformat(it["updated_at"].replace("Z", "+00:00"))
                except ValueError:
                    pass
            out.append(
                {
                    "source": "Greenhouse",
                    "company": comp.capitalize(),
                    "title": it.get("title", ""),
                    "location": (it.get("location") or {}).get("name", ""),
                    "url": it.get("absolute_url", ""),
                    "description": clean_html(it.get("content", "")),
                    "published_dt": dt,
                }
            )
    return out


def fetch_lever(comp):
    out = []
    r = safe_get(f"{PROTO}{ATS_API_HOSTS['lever']}/v0/postings/{comp}?mode=json", ats="lever")
    if r and r.status_code == 200:
        for it in r.json():
            ms = it.get("createdAt")
            dt = datetime.fromtimestamp(ms / 1000.0, tz=UTC) if ms else None
            out.append(
                {
                    "source": "Lever",
                    "company": comp.capitalize(),
                    "title": it.get("text", ""),
                    "location": (it.get("categories") or {}).get("location", ""),
                    "url": it.get("hostedUrl", ""),
                    "description": clean_html(it.get("descriptionPlain") or it.get("description", "")),
                    "published_dt": dt,
                }
            )
    return out


def fetch_ashby(comp):
    out = []
    r = safe_get(f"{PROTO}{ATS_API_HOSTS['ashby']}/posting-api/job-board/{comp}", ats="ashby")
    if r and r.status_code == 200:
        for it in r.json().get("jobs", []):
            loc = ("Remote - " + it.get("location", "")) if it.get("isRemote") else it.get("location", "")
            out.append(
                {
                    "source": "Ashby",
                    "company": comp.capitalize(),
                    "title": it.get("title", ""),
                    "location": loc,
                    "url": it.get("jobUrl", ""),
                    "description": clean_html(it.get("descriptionHtml") or it.get("descriptionPlain", "")),
                    "published_dt": None,
                }
            )
    return out


def fetch_smartrecruiters(comp):
    out = []
    r = safe_get(
        f"{PROTO}{ATS_API_HOSTS['smartrecruiters']}/v1/companies/{comp}/postings?limit=100", ats="smartrecruiters"
    )
    if r and r.status_code == 200:
        for it in r.json().get("content", []):
            lo = it.get("location") or {}
            loc = ("Remote " if lo.get("remote") else "") + f"{lo.get('city', '')} {lo.get('country', '')}".strip()
            out.append(
                {
                    "source": "SmartRecruiters",
                    "company": comp.capitalize(),
                    "title": it.get("name", ""),
                    "location": loc,
                    "url": PROTO + ".".join(["jobs", "smartrecruiters", "com"]) + f"/{comp}/{it.get('id', '')}",
                    "description": f"{it.get('name', '')} {loc}",
                    "published_dt": None,
                }
            )
    return out


def fetch_workday(ep):
    out = []
    try:
        r = SESSION.post(
            ep["url"],
            json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": "Engineer"},
            timeout=15,
            host_policy=WORKDAY_HOSTS.__contains__,
        )
        if r.status_code == 200:
            for it in r.json().get("jobPostings", []):
                out.append(
                    {
                        "source": "Workday",
                        "company": ep["company"],
                        "title": it.get("title", ""),
                        "location": it.get("locationsText", ""),
                        "url": ep["base"] + it.get("externalPath", ""),
                        "description": f"{it.get('title', '')} {it.get('locationsText', '')} Remote",
                        "published_dt": None,
                    }
                )
    except Exception:
        # Keep any postings parsed before the response failed.
        return out
    return out


def fetch_gupy(q):
    out = []
    portal_host = ".".join(["portal", "gupy", "io"])
    r = safe_get(
        f"{PROTO}{portal_host}/vagas?searchTerm={urllib.parse.quote(q)}&workplaceType=remote",
        headers={"Accept": "text/html"},
        ats="gupy",
        same_origin=True,
    )
    if r and r.status_code == 200:
        for jurl in list(dict.fromkeys(re.findall(r"https://[a-z0-9-]+\.gupy\.io/job/[A-Za-z0-9_=+-]+", r.text)))[:10]:
            rj = safe_get(jurl, timeout=10, ats="gupy", same_origin=True)
            if rj and rj.status_code == 200:
                soup = BeautifulSoup(rj.text, "html.parser")
                h1 = soup.find("h1")
                if h1:
                    out.append(
                        {
                            "source": "Gupy",
                            "company": urllib.parse.urlparse(jurl).netloc.split(".")[0].capitalize(),
                            "title": clean_html(h1.get_text(" ")),
                            "location": "Remote - Brazil",
                            "url": jurl,
                            "description": clean_html(soup.get_text(" "))[:3000],
                            "published_dt": None,
                        }
                    )
    return out


def fetch_remoteok():
    out = []
    r = safe_get(f"{PROTO}{ATS_API_HOSTS['remoteok']}/api", ats="remoteok")
    if r and r.status_code == 200:
        data = r.json()
        for it in data[1:] if isinstance(data, list) else []:
            smin = it.get("salary_min") or ""
            out.append(
                {
                    "source": "RemoteOK",
                    "company": it.get("company", ""),
                    "title": it.get("position", ""),
                    "location": it.get("location", "Worldwide"),
                    "url": it.get("url", ""),
                    "description": (f"${smin}/year " if smin else "") + clean_html(it.get("description", "")),
                    "published_dt": None,
                }
            )
    return out


def fetch_weworkremotely():
    out = []
    r = safe_get(
        f"{PROTO}{ATS_API_HOSTS['weworkremotely']}/categories/remote-customer-support-jobs.rss", ats="weworkremotely"
    )
    if r and r.status_code == 200:
        soup = BeautifulSoup(r.text, "html.parser")
        for it in soup.find_all("item")[:25]:
            title_tag = it.find("title")
            raw_t = title_tag.get_text(strip=True) if title_tag else ""
            pts = raw_t.split(":", 1)
            region_tag = it.find("region")
            reg = region_tag.get_text(strip=True) if region_tag else "Remote - Unspecified"
            desc_tag = it.find("description")
            dsc = desc_tag.get_text(" ", strip=True) if desc_tag else ""
            lnk_m = re.search(r"<link>(https?://[^<]+)</link>", str(it))
            lnk = lnk_m.group(1).strip() if lnk_m else ""
            out.append(
                {
                    "source": "WeWorkRemotely",
                    "company": pts[0].strip() if len(pts) > 1 else "WWR",
                    "title": pts[1].strip() if len(pts) > 1 else pts[0],
                    "location": reg,
                    "url": lnk,
                    "description": clean_html(dsc),
                    "published_dt": None,
                }
            )
    return out


def fetch_jobicy():
    out = []
    r = safe_get(f"{PROTO}{ATS_API_HOSTS['jobicy']}/api/v2/remote-jobs?count=50&geo=latam", ats="jobicy")
    if r and r.status_code == 200:
        for it in r.json().get("jobs", []):
            out.append(
                {
                    "source": "Jobicy LATAM",
                    "company": it.get("companyName", ""),
                    "title": it.get("jobTitle", ""),
                    "location": it.get("jobGeo", "LATAM"),
                    "url": it.get("url", ""),
                    "description": clean_html(it.get("jobDescription", "")),
                    "published_dt": None,
                }
            )
    return out


def fetch_remotive():
    out = []
    for cat in ("customer-support", "devops-sysadmin", "software-dev"):
        r = safe_get(f"{PROTO}{ATS_API_HOSTS['remotive']}/api/remote-jobs?category={cat}&limit=40", ats="remotive")
        if r and r.status_code == 200:
            for it in r.json().get("jobs") or []:
                out.append(
                    {
                        "source": "Remotive (USD)",
                        "company": it.get("company_name", "Remotive"),
                        "title": it.get("title", ""),
                        "location": it.get("candidate_required_location") or "Worldwide",
                        "url": it.get("url", ""),
                        "description": f"{it.get('salary', '')}\n{clean_html(it.get('description', ''))}",
                        "published_dt": None,
                    }
                )
    return out


def fetch_himalayas():
    out = []
    r = safe_get(f"{PROTO}{ATS_API_HOSTS['himalayas']}/jobs/api?limit=50", ats="himalayas")
    if r and r.status_code == 200:
        for it in r.json().get("jobs") or []:
            locs = it.get("locationRestrictions") or []
            out.append(
                {
                    "source": "Himalayas (USD)",
                    "company": it.get("companyName", "Himalayas"),
                    "title": it.get("title", ""),
                    "location": ", ".join(locs) if locs else "Worldwide",
                    "url": it.get("applicationLink") or it.get("guid", ""),
                    "description": clean_html(it.get("description", "")),
                    "published_dt": None,
                }
            )
    return out


def fetch_linkedin(q, loc):
    out = []
    li_host = ".".join(["www", "linkedin", "com"])
    query = urllib.parse.urlencode({"keywords": q, "location": loc, "f_WT": "2", "f_TPR": "r2592000", "start": 0})
    url = f"{PROTO}{li_host}/jobs-guest/jobs/api/seeMoreJobPostings/search?{query}"
    r = safe_get(url, timeout=15, ats="linkedin", allow_redirects=False)
    if r and r.status_code == 200:
        for card in re.findall(r"<li[^>]*>(.*?)</li>", r.text, re.S):
            tm_m = re.search(r"base-search-card__title[^>]*>(.*?)</h3>", card, re.S)
            cm_m = re.search(r"base-search-card__subtitle[^>]*>(.*?)</h4>", card, re.S)
            um_m = re.search(r'href="([^"]*linkedin\.com/jobs/view/[^"?]+)', card)
            if tm_m and cm_m and um_m:
                out.append(
                    {
                        "source": "LinkedIn",
                        "company": clean_html(cm_m.group(1)),
                        "title": clean_html(tm_m.group(1)),
                        "location": f"Remote - {loc}",
                        "url": um_m.group(1),
                        "description": f"{clean_html(tm_m.group(1))} {clean_html(cm_m.group(1))} Remote {loc}",
                        "published_dt": None,
                    }
                )
    return out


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


def send_telegram(token, chat_id, job, fit, sal, tz):
    c, t, u = job["company"], job["title"], (job.get("url") or "").strip()
    if not u.startswith(PROTO):
        return False
    ats = ", ".join(fit["top_ats"]) or "Technical Skills"
    mis = ", ".join(fit["missing"]) or "None"
    conn_cnt = sum(
        v
        for k, v in getattr(cfg, "NETWORK_CONNECTIONS", {}).items()
        if k.lower() in c.lower() or c.lower() in k.lower()
    )
    net_line = f"<b>Referral Network:</b> {conn_cnt} LinkedIn connection(s) at this company!\n" if conn_cnt else ""
    msg = (
        f"<b>NEW JOB MATCH ({fit['fit_percent']}% FIT)</b>\n"
        f"<b>Company:</b> {html_lib.escape(c)}\n"
        f"<b>Role:</b> {html_lib.escape(t)}\n"
        f"<b>Location:</b> {html_lib.escape(job['location'])} ({job['source']})\n"
        f"<b>Salary:</b> {html_lib.escape(sal)}\n"
        f"<b>ATS Top 5:</b> {html_lib.escape(ats)}\n"
        f"<b>Missing keywords:</b> {html_lib.escape(mis)}\n\n"
        f"{net_line}"
        f"<a href='{html_lib.escape(u)}'>Apply now</a>"
    )
    try:
        r = SESSION.post(
            PROTO + "api.telegram.org" + f"/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": msg, "parse_mode": "HTML", "disable_web_page_preview": True},
            timeout=15,
        )
        return r.status_code == 200
    except Exception:
        return False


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


def run_monitor():
    enforce_private_actions_guard()
    prof = cfg.load_runtime_profile()
    tok, cid = os.environ.get("TELEGRAM_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
    use_email = (prof.get("notification_channel") == "email") or (not tok and bool(os.environ.get("GMAIL_USER")))
    email_lines, seen = [], load_seen_jobs()

    tasks = []
    with ThreadPoolExecutor(max_workers=cfg.MAX_WORKERS) as ex:
        for c in cfg.ATS_BOARDS["greenhouse"]:
            tasks.append(ex.submit(fetch_greenhouse, c))
        for c in cfg.ATS_BOARDS["lever"]:
            tasks.append(ex.submit(fetch_lever, c))
        for c in cfg.ATS_BOARDS["ashby"]:
            tasks.append(ex.submit(fetch_ashby, c))
        for c in cfg.EMPRESAS_SMARTRECRUITERS:
            tasks.append(ex.submit(fetch_smartrecruiters, c))
        for w in cfg.WORKDAY_ENDPOINTS:
            tasks.append(ex.submit(fetch_workday, w))
        for q in cfg.GUPY_SHORT_QUERIES:
            tasks.append(ex.submit(fetch_gupy, q))
        tasks.extend(
            [
                ex.submit(fetch_remoteok),
                ex.submit(fetch_weworkremotely),
                ex.submit(fetch_jobicy),
                ex.submit(fetch_remotive),
                ex.submit(fetch_himalayas),
            ]
        )
        for lq in cfg.LINKEDIN_BOOLEAN_QUERIES:
            tasks.append(ex.submit(fetch_linkedin, lq, prof.get("target_region") or "Brazil"))
        raw_jobs = [j for f in as_completed(tasks) for j in (f.result() or [])]

    logger.info(f"Collected {len(raw_jobs)} raw job postings.")
    sent, evaluated_jobs, approved_jobs, seen_round = 0, [], [], set()
    for j in raw_jobs:
        c, t = (j.get("company") or "").strip(), (j.get("title") or "").strip()
        if not c or not t or not j.get("url"):
            continue
        h = compute_job_hash(c, t)
        if h in seen or h in seen_round:
            continue
        seen_round.add(h)
        if not is_within_max_age(j.get("published_dt")):
            continue
        ok, sal = passes_mandatory_filters(t, j.get("location", ""), j.get("description", ""))
        if not ok:
            continue
        fit = evaluate_job_fit(t, j.get("description", ""))
        evaluated_jobs.append({"hash": h, "missing": fit["missing"]})
        if fit["fit_percent"] < cfg.MIN_FIT_PERCENT:
            continue
        approved_jobs.append(
            (fit["fit_percent"], h, c, t, j, fit, sal, analyze_and_validate_schedule(j.get("description", ""))[1])
        )

    approved_jobs.sort(key=lambda x: x[0], reverse=True)
    for fit_pct, h, c, t, j, fit, sal, tz in approved_jobs:
        if use_email:
            email_lines.append(f"[{fit_pct}% FIT] {c} - {t} ({j['location']}) | Salary: {sal} | Apply: {j['url']}")
            seen[h] = seen_job_record(c, t)
            sent += 1
        elif tok and cid and send_telegram(tok, cid, j, fit, sal, tz):
            seen[h] = seen_job_record(c, t)
            sent += 1
            time.sleep(0.4)

    upskill_txt = build_upskilling_summary(evaluated_jobs)
    if use_email:
        if email_lines:
            send_email_digest(
                f"AI Job Radar: {len(email_lines)} new job matches",
                "\n\n".join(email_lines) + (f"\n\n---\n{upskill_txt}" if upskill_txt else ""),
            )
        else:
            send_email_digest(
                "AI Job Radar: Scan completed (No new matches)",
                f"Checked {len(raw_jobs)} postings. No new matches today.\n\n{upskill_txt}",
            )
    elif tok and cid:
        if sent == 0:
            SESSION.post(
                PROTO + "api.telegram.org" + f"/bot{tok}/sendMessage",
                json={
                    "chat_id": cid,
                    "text": f"<b>SCAN COMPLETED — NO NEW MATCHES</b>\n<i>Checked {len(raw_jobs)} postings.</i>",
                    "parse_mode": "HTML",
                },
                timeout=15,
            )
        if upskill_txt:
            SESSION.post(
                PROTO + "api.telegram.org" + f"/bot{tok}/sendMessage",
                json={"chat_id": cid, "text": f"<pre>{html_lib.escape(upskill_txt)}</pre>", "parse_mode": "HTML"},
                timeout=15,
            )

    save_seen_jobs(seen)
    logger.info(f"Completed. Sent: {sent}")


if __name__ == "__main__":
    run_monitor()
