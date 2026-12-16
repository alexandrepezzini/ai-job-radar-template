"""Unified verified public company catalog, passive health state, and stratified batch slicing."""

from __future__ import annotations

import json
import os
import re
import stat
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal, TypedDict

import ats_registry
import career_pages_registry
import config as cfg

CATALOG_PATH = Path("state/company_catalog.json")
CATALOG_SCHEMA_VERSION = 1
_MAX_CATALOG_BYTES = 4_000_000
MAX_CATALOG_ENTRIES = 1200

SupportedAts = Literal[
    "greenhouse",
    "greenhouse_eu",
    "ashby",
    "lever",
    "lever_eu",
    "smartrecruiters",
    "workable",
    "recruitee",
    "inhire",
    "workday",
    "deel_careers",
    "sigma_sitemap",
    "amazon_jobs",
    "atlassian_careers",
    "json_ld",
]

SUPPORTED_ATS: tuple[SupportedAts, ...] = (
    "greenhouse",
    "greenhouse_eu",
    "ashby",
    "lever",
    "lever_eu",
    "smartrecruiters",
    "workable",
    "recruitee",
    "inhire",
    "workday",
    "deel_careers",
    "sigma_sitemap",
    "amazon_jobs",
    "atlassian_careers",
    "json_ld",
)

CatalogCategory = Literal["top_it", "cyber", "outsourcing", "faang"]
CatalogStatus = Literal["active", "quarantined"]

_ATS_MAP: dict[str, SupportedAts] = {
    "greenhouse": "greenhouse",
    "greenhouse_eu": "greenhouse_eu",
    "ashby": "ashby",
    "lever": "lever",
    "lever_eu": "lever_eu",
    "smartrecruiters": "smartrecruiters",
    "workable": "workable",
    "recruitee": "recruitee",
    "inhire": "inhire",
    "workday": "workday",
    "deel_careers": "deel_careers",
    "sigma_sitemap": "sigma_sitemap",
    "amazon_jobs": "amazon_jobs",
    "atlassian_careers": "atlassian_careers",
    "json_ld": "json_ld",
}
_CATEGORY_MAP: dict[str, CatalogCategory] = {
    "top_it": "top_it",
    "cyber": "cyber",
    "outsourcing": "outsourcing",
    "faang": "faang",
}
_CYBER_LEGACY_SLUGS: frozenset[str] = frozenset({
    "abnormalsecurity",
    "auth0",
    "biocatch",
    "chainguard",
    "cloudflare",
    "crowdstrike",
    "cyberark",
    "drata",
    "fortinet",
    "ninjaone",
    "okta",
    "paloaltonetworks",
    "qualys",
    "rapid7",
    "sardine",
    "semgrep",
    "sentinelone",
    "snyk",
    "splunk",
    "tenable",
    "tempest",
    "vanta",
    "wiz",
    "wizinc",
    "zscaler",
})


class CatalogEntry(TypedDict):
    id: str
    company: str
    ats: SupportedAts
    slug: str
    endpoint: str | None
    base_url: str | None
    careers_url: str | None
    category: CatalogCategory
    status: CatalogStatus
    verified_at: str
    last_checked_at: str | None
    last_ok_at: str | None
    last_http_status: int | None
    last_job_count: int
    consecutive_failures: int
    consecutive_zero_jobs: int
    consecutive_rate_limits: int
    needs_relocation: bool
    next_recheck_at: str | None
    relocated_from: str | None
    relocated_at: str | None


def entry_id(ats: str, slug: str) -> str:
    clean_slug = re.sub(r"[^a-z0-9_.-]+", "-", slug.strip().lower()).strip("-") or "default"
    return f"{ats.strip().lower()}:{clean_slug}"


def _clean_str(value: object, max_len: int = 512) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", value).split())
    return cleaned[:max_len] if cleaned else None


def _utc_iso(value: object) -> str | None:
    if not isinstance(value, str) or "T" not in value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC).isoformat()
    return dt.astimezone(UTC).isoformat()


def _copy_entry(entry: CatalogEntry) -> CatalogEntry:
    return CatalogEntry(
        id=entry["id"],
        company=entry["company"],
        ats=entry["ats"],
        slug=entry["slug"],
        endpoint=entry["endpoint"],
        base_url=entry["base_url"],
        careers_url=entry["careers_url"],
        category=entry["category"],
        status=entry["status"],
        verified_at=entry["verified_at"],
        last_checked_at=entry["last_checked_at"],
        last_ok_at=entry["last_ok_at"],
        last_http_status=entry["last_http_status"],
        last_job_count=entry["last_job_count"],
        consecutive_failures=entry["consecutive_failures"],
        consecutive_zero_jobs=entry["consecutive_zero_jobs"],
        consecutive_rate_limits=entry["consecutive_rate_limits"],
        needs_relocation=entry["needs_relocation"],
        next_recheck_at=entry["next_recheck_at"],
        relocated_from=entry["relocated_from"],
        relocated_at=entry["relocated_at"],
    )


def make_catalog_entry(
    *,
    company: str,
    ats: SupportedAts,
    slug: str,
    category: CatalogCategory = "top_it",
    endpoint: str | None = None,
    base_url: str | None = None,
    careers_url: str | None = None,
    verified_at: str | None = None,
    last_job_count: int = 0,
) -> CatalogEntry:
    now_iso = _utc_iso(verified_at) or datetime.now(UTC).isoformat()
    clean_company = _clean_str(company, 128) or slug
    clean_slug = slug.strip().lower()
    return CatalogEntry(
        id=entry_id(ats, clean_slug),
        company=clean_company,
        ats=ats,
        slug=clean_slug,
        endpoint=_clean_str(endpoint, 1024),
        base_url=_clean_str(base_url, 1024),
        careers_url=career_pages_registry.safe_career_url(careers_url) if careers_url else None,
        category=category,
        status="active",
        verified_at=now_iso,
        last_checked_at=None,
        last_ok_at=now_iso if last_job_count > 0 else None,
        last_http_status=200 if last_job_count > 0 else None,
        last_job_count=max(0, int(last_job_count)),
        consecutive_failures=0,
        consecutive_zero_jobs=0,
        consecutive_rate_limits=0,
        needs_relocation=False,
        next_recheck_at=None,
        relocated_from=None,
        relocated_at=None,
    )


def _narrow_ats(value: object) -> SupportedAts:
    if isinstance(value, str) and value in _ATS_MAP:
        return _ATS_MAP[value]
    raise ValueError(f"Unsupported ATS provider: {value!r}")


def _narrow_category(value: object) -> CatalogCategory:
    if isinstance(value, str) and value in _CATEGORY_MAP:
        return _CATEGORY_MAP[value]
    raise ValueError(f"Invalid catalog category: {value!r}")


def _narrow_status(value: object) -> CatalogStatus:
    if value == "active":
        return "active"
    if value == "quarantined":
        return "quarantined"
    raise ValueError(f"Invalid catalog status: {value!r}")


def _non_neg_int(value: object, *, default: int = 0) -> int:
    if type(value) is not int or value < 0:
        return default
    return value


def _validate_entry(raw: object) -> CatalogEntry:
    if not isinstance(raw, dict):
        raise ValueError("Catalog entry must be a JSON object")
    ats = _narrow_ats(raw.get("ats"))
    slug = _clean_str(raw.get("slug"), 128)
    company = _clean_str(raw.get("company"), 128)
    if not slug or not company:
        raise ValueError("Catalog entry missing slug or company")
    slug_low = slug.lower()
    cid = _clean_str(raw.get("id"), 160) or entry_id(ats, slug_low)
    category = _narrow_category(raw.get("category", "top_it"))
    status = _narrow_status(raw.get("status", "active"))
    verified_at = _utc_iso(raw.get("verified_at")) or datetime.now(UTC).isoformat()

    endpoint = _clean_str(raw.get("endpoint"), 1024)
    base_url = _clean_str(raw.get("base_url"), 1024)
    raw_careers = raw.get("careers_url")
    careers_url = career_pages_registry.safe_career_url(raw_careers) if raw_careers else None

    raw_http = raw.get("last_http_status")
    last_http = raw_http if type(raw_http) is int and 100 <= raw_http <= 999 else None

    return CatalogEntry(
        id=cid,
        company=company,
        ats=ats,
        slug=slug_low,
        endpoint=endpoint,
        base_url=base_url,
        careers_url=careers_url,
        category=category,
        status=status,
        verified_at=verified_at,
        last_checked_at=_utc_iso(raw.get("last_checked_at")),
        last_ok_at=_utc_iso(raw.get("last_ok_at")),
        last_http_status=last_http,
        last_job_count=_non_neg_int(raw.get("last_job_count"), default=0),
        consecutive_failures=_non_neg_int(raw.get("consecutive_failures"), default=0),
        consecutive_zero_jobs=_non_neg_int(raw.get("consecutive_zero_jobs"), default=0),
        consecutive_rate_limits=_non_neg_int(raw.get("consecutive_rate_limits"), default=0),
        needs_relocation=bool(raw.get("needs_relocation", False)),
        next_recheck_at=_utc_iso(raw.get("next_recheck_at")),
        relocated_from=_clean_str(raw.get("relocated_from"), 160),
        relocated_at=_utc_iso(raw.get("relocated_at")),
    )


def _quarantine_corrupt_file(path: Path) -> None:
    quarantine = path.with_name(f"{path.name}.quarantine")
    try:
        quarantine.write_bytes(path.read_bytes())
    except OSError:
        return


def _regular_readable(path: Path) -> bool:
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Unsafe catalog path (symlink)")
    try:
        st = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("Unsafe catalog path (not a regular file)")
    return True


def load_catalog(path: Path | None = None) -> list[CatalogEntry]:
    """Load state/company_catalog.json atomically; quarantine corrupt JSON instead of crashing."""
    target = path if path is not None else CATALOG_PATH
    try:
        if not _regular_readable(target):
            return []
        raw_bytes = target.read_bytes()
    except OSError:
        return []
    if len(raw_bytes) > _MAX_CATALOG_BYTES:
        _quarantine_corrupt_file(target)
        return []
    try:
        data: object = json.loads(raw_bytes)
        if isinstance(data, dict):
            if data.get("schema_version") not in (None, CATALOG_SCHEMA_VERSION):
                raise ValueError("Unsupported catalog schema_version")
            rows = data.get("entries", [])
        elif isinstance(data, list):
            rows = data
        else:
            raise ValueError("Catalog JSON root must be an object or list")
        if not isinstance(rows, list) or len(rows) > MAX_CATALOG_ENTRIES:
            raise ValueError("Catalog entries malformed or oversized")
        dedup: dict[str, CatalogEntry] = {}
        for item in rows:
            validated = _validate_entry(item)
            dedup[validated["id"]] = validated
        return sorted(dedup.values(), key=lambda e: e["id"])
    except (ValueError, UnicodeDecodeError):
        _quarantine_corrupt_file(target)
        return []


def save_catalog(entries: Iterable[CatalogEntry], path: Path | None = None, *, now: datetime | None = None) -> None:
    """Persist catalog atomically in deterministic ID order, refusing symlink targets."""
    target = path if path is not None else CATALOG_PATH
    if target.is_symlink() or target.parent.is_symlink() or (target.parent.exists() and not target.parent.is_dir()):
        raise ValueError("Unsafe catalog path")
    dedup: dict[str, CatalogEntry] = {}
    for entry in entries:
        validated = _validate_entry(entry)
        dedup[validated["id"]] = validated
    ordered = sorted(dedup.values(), key=lambda e: e["id"])[:MAX_CATALOG_ENTRIES]
    payload = {
        "schema_version": CATALOG_SCHEMA_VERSION,
        "updated_at": (now or datetime.now(UTC)).astimezone(UTC).isoformat(),
        "total_entries": len(ordered),
        "entries": ordered,
    }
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
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp_path, target)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def _legacy_entries(ats_registry_path: Path | None = None) -> list[CatalogEntry]:
    """Build public catalog entries from runtime ATS lists and ats_registry.json."""
    out: list[CatalogEntry] = []
    now_iso = datetime.now(UTC).isoformat()

    try:
        if ats_registry_path is None:
            reg = ats_registry.load_registry()
        else:
            reg_data = json.loads(ats_registry_path.read_text(encoding="utf-8")) if ats_registry_path.exists() else {}
            reg = {
                ats: list(dict.fromkeys(s for s in reg_data.get(ats, []) if ats_registry.valid_slug(s)))
                for ats in ats_registry.SUPPORTED_ATS
            }
    except (OSError, ValueError):
        reg = {"greenhouse": [], "lever": [], "ashby": []}

    def _cat_for(slug: str) -> CatalogCategory:
        return "cyber" if slug.lower() in _CYBER_LEGACY_SLUGS else "top_it"

    gh_list = list(cfg.ATS_BOARDS.get("greenhouse", [])) or list(cfg.GREENHOUSE_COMPANIES)
    lv_list = list(cfg.ATS_BOARDS.get("lever", [])) or list(cfg.LEVER_COMPANIES)
    ash_list = list(cfg.ATS_BOARDS.get("ashby", [])) or list(cfg.ASHBY_COMPANIES)

    for slug in dict.fromkeys([*gh_list, *reg.get("greenhouse", [])]):
        out.append(
            make_catalog_entry(
                company=slug.capitalize(), ats="greenhouse", slug=slug, category=_cat_for(slug), verified_at=now_iso,
            )
        )
    for slug in dict.fromkeys([*lv_list, *reg.get("lever", [])]):
        out.append(
            make_catalog_entry(
                company=slug.capitalize(), ats="lever", slug=slug, category=_cat_for(slug), verified_at=now_iso,
            )
        )
    for slug in dict.fromkeys([*ash_list, *reg.get("ashby", [])]):
        out.append(
            make_catalog_entry(
                company=slug.capitalize(), ats="ashby", slug=slug, category=_cat_for(slug), verified_at=now_iso,
            )
        )
    for slug in dict.fromkeys(cfg.SMARTRECRUITERS_COMPANIES):
        out.append(
            make_catalog_entry(
                company=slug.capitalize(),
                ats="smartrecruiters",
                slug=slug,
                category=_cat_for(slug),
                verified_at=now_iso,
            )
        )
    for ep in cfg.WORKDAY_ENDPOINTS:
        comp = str(ep.get("company") or "").strip()
        url = str(ep.get("url") or "").strip()
        base = str(ep.get("base") or "").strip()
        if comp and url:
            slug = re.sub(r"[^a-z0-9]+", "-", comp.lower()).strip("-") or "workday"
            out.append(
                make_catalog_entry(
                    company=comp,
                    ats="workday",
                    slug=slug,
                    endpoint=url,
                    base_url=base or None,
                    category=_cat_for(comp.replace(" ", "")),
                    verified_at=now_iso,
                )
            )
    return out


def load_unified_entries(
    catalog_path: Path | None = None,
    ats_registry_path: Path | None = None,
    *,
    include_quarantined: bool = False,
    include_legacy: bool | None = None,
) -> list[CatalogEntry]:
    """Load catalog entries merged with dynamic ats_registry and config fallbacks.

    Catalog entries take precedence, and any catalog entry with ``relocated_from``
    suppresses the stale legacy entry it replaced.
    """
    target_cat = catalog_path if catalog_path is not None else CATALOG_PATH
    catalog_entries = load_catalog(target_cat)
    use_legacy = True if include_legacy is None else include_legacy

    by_id: dict[str, CatalogEntry] = {}
    superseded_ids: set[str] = set()
    for entry in catalog_entries:
        by_id[entry["id"]] = entry
        if entry["relocated_from"]:
            superseded_ids.add(entry["relocated_from"])

    if use_legacy:
        for legacy in _legacy_entries(ats_registry_path=ats_registry_path):
            if legacy["id"] not in by_id and legacy["id"] not in superseded_ids:
                by_id[legacy["id"]] = legacy

    result = sorted(by_id.values(), key=lambda e: (e["ats"], e["id"]))
    if include_quarantined:
        return result
    return [entry for entry in result if entry["status"] == "active"]


def slice_entries_for_batch(
    entries: Sequence[CatalogEntry],
    batch_index: int,
    batch_total: int,
) -> list[CatalogEntry]:
    """Deterministically slice active entries across ``1..batch_total`` via stratified round-robin."""
    if batch_total < 1:
        raise ValueError("batch_total must be >= 1")
    if batch_index < 1 or batch_index > batch_total:
        raise ValueError(f"batch_index {batch_index} out of range 1..{batch_total}")

    active = sorted((e for e in entries if e["status"] == "active"), key=lambda e: (e["ats"], e["id"]))
    return [entry for idx, entry in enumerate(active) if (idx % batch_total) == (batch_index - 1)]


def record_fetch_outcome(
    entry: CatalogEntry,
    *,
    http_status: int | None,
    job_count: int,
    error: str | None = None,
    now: datetime | None = None,
) -> CatalogEntry:
    """Update passive reachability health counters without misclassifying 429/999 rate limits."""
    now_iso = (now or datetime.now(UTC)).astimezone(UTC).isoformat()
    updated = _copy_entry(entry)
    updated["last_checked_at"] = now_iso
    if http_status is not None:
        updated["last_http_status"] = http_status

    if http_status == 200 and job_count > 0:
        updated["status"] = "active"
        updated["last_ok_at"] = now_iso
        updated["last_job_count"] = int(job_count)
        updated["consecutive_failures"] = 0
        updated["consecutive_zero_jobs"] = 0
        updated["consecutive_rate_limits"] = 0
        updated["needs_relocation"] = False
        updated["next_recheck_at"] = None
        return updated

    if http_status in (429, 999):
        updated["consecutive_rate_limits"] = entry["consecutive_rate_limits"] + 1
        return updated

    if http_status == 200 and job_count <= 0:
        updated["last_job_count"] = 0
        updated["consecutive_failures"] = 0
        updated["consecutive_zero_jobs"] = entry["consecutive_zero_jobs"] + 1
        updated["consecutive_rate_limits"] = 0
        if updated["consecutive_zero_jobs"] >= 5:
            updated["needs_relocation"] = True
        return updated

    updated["last_job_count"] = 0
    updated["consecutive_failures"] = entry["consecutive_failures"] + 1
    threshold = 2 if http_status in (404, 410) else 3
    if updated["consecutive_failures"] >= threshold:
        updated["needs_relocation"] = True
    _ = error
    return updated
