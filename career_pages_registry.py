"""Validated direct career page state and structured posting extraction.

The private repository retains company names, page HTTPS URLs and scan metadata.
Posting bodies are processed in memory using the existing monitor and audit flows.
Remove a registry entry to stop tracking that page. Git history retains prior state.
"""

import json
import os
import unicodedata
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal, TypedDict
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from core_setup import sanitize_untrusted_text
from outbound_https import OutboundPolicyError, https_target

REGISTRY_PATH = Path("state/discovered_career_pages.json")
MAX_ACTIVE_COMPANIES = 150
BLOCKED_DOMAINS = frozenset({
    "linkedin.com", "glassdoor.com", "indeed.com", "ziprecruiter.com", "catho.com.br",
    "infojobs.com.br", "facebook.com", "instagram.com", "x.com", "twitter.com",
    "bing.com", "google.com", "youtube.com", "reddit.com", "monster.com", "jooble.org",
    "simplyhired.com", "talent.com", "careerbuilder.com", "wikipedia.org",
})
DiscoveryOrigin = Literal["connections", "alike"]


class CareerPage(TypedDict):
    company: str
    careers_url: str
    discovered_from: DiscoveryOrigin
    added_at: str
    consecutive_empty_or_failed: int
    paused_until: str | None
    last_checked_at: str | None


class JobPosting(TypedDict):
    title: str
    company: str
    location: str
    url: str
    description: str
    datePosted: str


def company_key(company: str) -> str:
    normalized = unicodedata.normalize("NFKD", company.casefold())
    return "".join(char for char in normalized if char.isalnum())


def public_company_host(host: str) -> bool:
    try:
        ip_address(host)
    except ValueError:
        return "." in host and not host.endswith((".localhost", ".local", ".internal", ".home.arpa")) and not any(
            host == domain or host.endswith("." + domain) for domain in BLOCKED_DOMAINS
        )
    return False


def safe_career_url(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 2048:
        return None
    try:
        url, _, _ = https_target(value, public_company_host)
        parts = urlsplit(url)
        return url if not parts.query and not parts.fragment else None
    except (OutboundPolicyError, ValueError):
        return None


def _utc_time(value: object) -> datetime | None:
    if not isinstance(value, str) or "T" not in value:
        return None
    try:
        result = datetime.fromisoformat(value)
    except ValueError:
        return None
    return result if result.utcoffset() == timedelta(0) else None


def _entry(value: object) -> CareerPage:
    if not isinstance(value, dict) or value.keys() != CareerPage.__required_keys__:
        raise ValueError("Invalid career page fields")
    company, origin, added = value["company"], value["discovered_from"], value["added_at"]
    url = safe_career_url(value["careers_url"])
    failures, paused, checked = (
        value["consecutive_empty_or_failed"], value["paused_until"], value["last_checked_at"],
    )
    if (
        not isinstance(company, str) or not company.strip() or len(company) > 128
        or any(not char.isprintable() for char in company)
        or url is None or origin not in ("connections", "alike")
        or not isinstance(added, str) or _utc_time(added) is None
        or type(failures) is not int or failures < 0
        or (paused is not None and _utc_time(paused) is None)
        or (checked is not None and _utc_time(checked) is None)
    ):
        raise ValueError("Invalid career page values")
    return CareerPage(company=company, careers_url=url, discovered_from=origin, added_at=added,
                      consecutive_empty_or_failed=failures, paused_until=paused, last_checked_at=checked)


def _entries(value: object) -> list[CareerPage]:
    if not isinstance(value, list) or len(value) > MAX_ACTIVE_COMPANIES:
        raise ValueError("Invalid career page registry")
    entries = [_entry(row) for row in value]
    if (
        len({row["careers_url"] for row in entries}) != len(entries)
        or len({row["company"].casefold() for row in entries}) != len(entries)
    ):
        raise ValueError("Duplicate career page registry entry")
    return entries


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate career page field")
    return fields


def load_career_pages(path: Path | None = None) -> list[CareerPage]:
    target = path if path is not None else REGISTRY_PATH
    try:
        with target.open("rb") as handle:
            data = handle.read(512_001)
    except FileNotFoundError:
        return []
    if len(data) > 512_000:
        raise ValueError("Career page registry exceeds byte limit")
    return _entries(json.loads(data, object_pairs_hook=_unique_fields))


def save_career_pages(entries: list[CareerPage], path: Path | None = None) -> None:
    target = path if path is not None else REGISTRY_PATH
    validated = _entries(entries)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent, delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(validated, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def new_page(company: str, url: str, origin: DiscoveryOrigin, now: datetime) -> CareerPage:
    return _entry(CareerPage(company=company, careers_url=url, discovered_from=origin,
                            added_at=now.astimezone(UTC).isoformat(), consecutive_empty_or_failed=0,
                            paused_until=None, last_checked_at=None))


def is_paused(page: CareerPage, now: datetime) -> bool:
    until = _utc_time(page["paused_until"])
    return until is not None and now < until


def weekly_scan_due(page: CareerPage, now: datetime) -> bool:
    checked = _utc_time(page["last_checked_at"])
    return not is_paused(page, now) and (
        checked is None or now.date().isocalendar()[:2] > checked.date().isocalendar()[:2]
    )


def record_outcome(page: CareerPage, now: datetime, relevant_matches: int) -> CareerPage:
    now = now.astimezone(UTC)
    if not weekly_scan_due(page, now):
        return page
    count = page["consecutive_empty_or_failed"] if page["paused_until"] is None else 0
    count = 0 if relevant_matches > 0 else count + 1
    return {
        **page, "last_checked_at": now.isoformat(), "consecutive_empty_or_failed": count,
        "paused_until": (now + timedelta(weeks=1)).isoformat() if count >= 3 else None,
    }


def _text(value: object, maximum: int = 256) -> str:
    return sanitize_untrusted_text(value, max_chars=maximum).strip() if isinstance(value, str) else ""


def _location(item: dict[str, object]) -> str:
    if item.get("jobLocationType") == "TELECOMMUTE":
        return "Remote"
    locations = item.get("jobLocation")
    for location in locations if isinstance(locations, list) else [locations]:
        address = location.get("address") if isinstance(location, dict) else None
        if isinstance(address, dict):
            locality = _text(address.get("addressLocality"))
            country = _text(address.get("addressCountry"))
            label = " ".join(filter(None, (locality, country)))
            if label:
                return label
        elif isinstance(address, str):
            return _text(address)
    return ""


def _posting(item: dict[str, object], page_url: str) -> JobPosting | None:
    kind = item.get("@type")
    if kind != "JobPosting" and not (isinstance(kind, list) and "JobPosting" in kind):
        return None
    title = _text(item.get("title"))
    organization = item.get("hiringOrganization")
    company = _text(organization.get("name")) if isinstance(organization, dict) else ""
    raw_url = item.get("url")
    if not title or not company or (raw_url is not None and not isinstance(raw_url, str)):
        return None
    try:
        url, _, _ = https_target(urljoin(page_url, raw_url or page_url))
    except (OutboundPolicyError, ValueError):
        return None
    raw = item.get("description")
    description = BeautifulSoup(raw[:32_000] if isinstance(raw, str) else "", "html.parser")
    for tag in description(["script", "style", "iframe", "template"]):
        tag.decompose()
    return JobPosting(title=title, company=company, location=_location(item), url=url,
                      description=_text(description.get_text("\n", strip=True), 16_000),
                      datePosted=_text(item.get("datePosted"), 64))


def extract_schema_org_jobpostings(html: str, page_url: str) -> list[JobPosting]:
    postings: list[JobPosting] = []
    soup = BeautifulSoup(html, "html.parser")
    for script in soup.find_all("script", type="application/ld+json", limit=100):
        try:
            payload: object = json.loads(script.string or "")
        except (ValueError, RecursionError):
            continue
        pending = [payload]
        for _ in range(2000):
            if not pending or len(postings) >= 500:
                break
            item = pending.pop()
            if isinstance(item, list):
                pending.extend(reversed(item[:2000]))
            elif isinstance(item, dict):
                posting = _posting(item, page_url)
                if posting is not None:
                    postings.append(posting)
                if "@graph" in item:
                    pending.append(item["@graph"])
    return postings
