"""Atomic weekly audit batch staging and idempotent finalize ledger (ADR-013)."""

from __future__ import annotations

import json
import os
import stat
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, TypedDict

AUDIT_STAGING_PATH = Path("state/audit_staging.json")
AUDIT_STAGING_SCHEMA_VERSION = 1
DEFAULT_AUDIT_BATCH_TOTAL = 4
WEEK_RETENTION_WEEKS = 2
_MAX_AUDIT_STAGING_BYTES = 5_000_000
MAX_NEAR_MISSES_PER_BATCH = 20
MAX_CANDIDATES_PER_BATCH = 15
MAX_GLASSDOOR_SAMPLES_PER_BATCH = 150


class StagedSourceFunnel(TypedDict):
    fetched: int
    unique: int
    recent: int
    mandatory: int
    eligible: int


class StagedNearMiss(TypedDict):
    company: str
    title: str
    location: str
    reason: str
    url: str
    lexical_percent: float
    fit_percent: float | None


class StagedDescriptionCandidate(TypedDict):
    company: str
    title: str
    location: str
    evidence: str
    url: str


class StagedSkillCandidate(TypedDict):
    company: str
    title: str
    location: str
    url: str
    matched: list[str]
    duration_gaps: list[str]
    required_matches: int


class StagedGlassdoorSample(TypedDict):
    company: str
    url: str
    source: str
    posting_board: str


class MergedAuditWeek(TypedDict):
    week_id: str
    already_finalized: bool
    expected_total: int
    completed_batches: list[int]
    missing_batches: list[int]
    budget_exceeded_batches: list[int]
    is_degraded: bool
    fetched_count: int
    unique_count: int
    duplicates: int
    malformed: int
    best_fit: float | None
    salary_counts: dict[str, int]
    health: dict[str, dict[str, Any]]
    sources: dict[str, StagedSourceFunnel]
    reasons: Counter[str]
    rate_limit_stats: Counter[str]
    filter_misses: list[StagedNearMiss]
    fit_misses: list[StagedNearMiss]
    title_misses: list[StagedNearMiss]
    low_fit_misses: list[StagedNearMiss]
    description_candidates: list[StagedDescriptionCandidate]
    skill_candidates: list[StagedSkillCandidate]
    new_boards: dict[str, list[str]]
    career_page_matches: dict[str, int]
    glassdoor_samples: list[StagedGlassdoorSample]


def week_id_for(now: datetime | None = None) -> str:
    """Return ISO calendar week identifier (YYYY-Www) in UTC."""
    dt = (now or datetime.now(UTC)).astimezone(UTC)
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _default_staging() -> dict[str, Any]:
    return {
        "schema_version": AUDIT_STAGING_SCHEMA_VERSION,
        "updated_at": "",
        "weeks": {},
    }


def _quarantine_file(path: Path) -> None:
    quarantine = path.with_name(f"{path.name}.quarantine")
    try:
        quarantine.write_bytes(path.read_bytes())
    except OSError:
        return


def load_audit_staging(path: Path | None = None) -> dict[str, Any]:
    """Load state/audit_staging.json, quarantining corrupt files fail-safely."""
    target = path if path is not None else AUDIT_STAGING_PATH
    if target.is_symlink() or target.parent.is_symlink():
        raise ValueError("Unsafe audit staging path")
    try:
        st = target.lstat()
    except FileNotFoundError:
        return _default_staging()
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("Unsafe audit staging file type")
    try:
        raw = target.read_bytes()
        if len(raw) > _MAX_AUDIT_STAGING_BYTES:
            raise ValueError("Audit staging exceeds size limit")
        loaded: object = json.loads(raw)
        if not isinstance(loaded, dict) or loaded.get("schema_version") not in (None, AUDIT_STAGING_SCHEMA_VERSION):
            raise ValueError("Invalid audit staging schema")
        weeks = loaded.get("weeks")
        if not isinstance(weeks, dict):
            raise ValueError("Invalid audit staging weeks map")
        return {
            "schema_version": AUDIT_STAGING_SCHEMA_VERSION,
            "updated_at": str(loaded.get("updated_at") or ""),
            "weeks": weeks,
        }
    except (OSError, ValueError, UnicodeDecodeError):
        _quarantine_file(target)
        return _default_staging()


def _prune_old_weeks(weeks: dict[str, Any], now: datetime) -> dict[str, Any]:
    cutoff = week_id_for(now - timedelta(weeks=WEEK_RETENTION_WEEKS))
    return {wid: wdata for wid, wdata in weeks.items() if isinstance(wid, str) and wid >= cutoff}


def save_audit_staging(state: Mapping[str, Any], path: Path | None = None, *, now: datetime | None = None) -> None:
    """Persist state/audit_staging.json atomically with 2-week retention pruning."""
    target = path if path is not None else AUDIT_STAGING_PATH
    if target.is_symlink() or target.parent.is_symlink():
        raise ValueError("Unsafe audit staging path")
    now_utc = (now or datetime.now(UTC)).astimezone(UTC)
    raw_weeks = state.get("weeks")
    weeks = _prune_old_weeks(dict(raw_weeks) if isinstance(raw_weeks, Mapping) else {}, now_utc)
    payload = {
        "schema_version": AUDIT_STAGING_SCHEMA_VERSION,
        "updated_at": now_utc.isoformat(),
        "weeks": weeks,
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


def has_pending_staged_week(state: Mapping[str, Any], week_id: str) -> bool:
    """Return True when ``week_id`` has at least one staged batch not yet finalized."""
    weeks = state.get("weeks")
    if not isinstance(weeks, Mapping):
        return False
    week = weeks.get(week_id)
    if not isinstance(week, Mapping):
        return False
    if week.get("finalized_at"):
        return False
    batches = week.get("batches")
    return isinstance(batches, Mapping) and bool(batches)


def _compact_near_misses(items: Iterable[Mapping[str, Any]]) -> list[StagedNearMiss]:
    out: list[StagedNearMiss] = []
    for item in items:
        fit_val = item.get("fit_percent")
        fit_num = round(float(fit_val), 2) if isinstance(fit_val, int | float) else None
        out.append({
            "company": str(item.get("company") or "")[:128],
            "title": str(item.get("title") or "")[:200],
            "location": str(item.get("location") or "")[:160],
            "reason": str(item.get("reason") or "")[:160],
            "url": str(item.get("url") or "")[:1024],
            "lexical_percent": round(float(item.get("lexical_percent") or 0.0), 2),
            "fit_percent": fit_num,
        })
        if len(out) >= MAX_NEAR_MISSES_PER_BATCH:
            break
    return out


def _compact_health(health: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    compact: dict[str, dict[str, Any]] = {}
    for label, metrics in health.items():
        desc = metrics.get("description_counts")
        fails = metrics.get("failure_counts")
        stops = metrics.get("pagination_stops")
        compact[str(label)[:80]] = {
            "jobs": int(metrics.get("jobs") or 0),
            "errors": int(metrics.get("errors") or 0),
            "collection_status": str(metrics.get("collection_status") or "complete"),
            "description_counts": {
                "description": int(desc.get("description", 0)) if isinstance(desc, Mapping) else 0,
                "title_location_only": int(desc.get("title_location_only", 0)) if isinstance(desc, Mapping) else 0,
                "missing": int(desc.get("missing", 0)) if isinstance(desc, Mapping) else 0,
            },
            "failure_counts": (
                {str(k)[:64]: int(v) for k, v in fails.items()} if isinstance(fails, Mapping) else {}
            ),
            "pagination_stops": (
                {str(k)[:64]: int(v) for k, v in stops.items()} if isinstance(stops, Mapping) else {}
            ),
        }
    return compact


def record_audit_batch(
    state: Mapping[str, Any],
    *,
    week_id: str,
    batch_index: int,
    batch_total: int,
    fetched_count: int,
    unique_count: int,
    duplicates: int,
    malformed: int,
    best_fit: float | None,
    salary_counts: Mapping[str, int],
    health: Mapping[str, Mapping[str, Any]],
    sources: Mapping[str, Mapping[str, int]],
    reasons: Mapping[str, int],
    rate_limit_stats: Mapping[str, int],
    filter_misses: Iterable[Mapping[str, Any]],
    fit_misses: Iterable[Mapping[str, Any]],
    title_misses: Iterable[Mapping[str, Any]],
    low_fit_misses: Iterable[Mapping[str, Any]],
    description_candidates: Iterable[Mapping[str, Any]],
    skill_candidates: Iterable[Mapping[str, Any]],
    new_boards: Mapping[str, Iterable[str]],
    career_page_matches: Mapping[str, int],
    glassdoor_samples: Iterable[Mapping[str, str]],
    budget_exceeded: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Idempotently record one weekly audit collect batch (compact aggregates only)."""
    now_iso = (now or datetime.now(UTC)).astimezone(UTC).isoformat()
    raw_weeks = state.get("weeks")
    weeks_map: dict[str, Any] = dict(raw_weeks) if isinstance(raw_weeks, Mapping) else {}
    existing_week = weeks_map.get(week_id)
    week: dict[str, Any] = dict(existing_week) if isinstance(existing_week, Mapping) else {}
    existing_batches = week.get("batches")
    batches: dict[str, Any] = dict(existing_batches) if isinstance(existing_batches, Mapping) else {}

    compact_sources: dict[str, StagedSourceFunnel] = {
        str(label)[:80]: {
            "fetched": int(counts.get("fetched", 0)),
            "unique": int(counts.get("unique", 0)),
            "recent": int(counts.get("recent", 0)),
            "mandatory": int(counts.get("mandatory", 0)),
            "eligible": int(counts.get("eligible", 0)),
        }
        for label, counts in sources.items()
    }
    compact_desc: list[StagedDescriptionCandidate] = [
        {
            "company": str(c.get("company") or "")[:128],
            "title": str(c.get("title") or "")[:200],
            "location": str(c.get("location") or "")[:160],
            "evidence": str(c.get("evidence") or "")[:120],
            "url": str(c.get("url") or "")[:1024],
        }
        for c in list(description_candidates)[:MAX_CANDIDATES_PER_BATCH]
    ]
    compact_skills: list[StagedSkillCandidate] = [
        {
            "company": str(c.get("company") or "")[:128],
            "title": str(c.get("title") or "")[:200],
            "location": str(c.get("location") or "")[:160],
            "url": str(c.get("url") or "")[:1024],
            "matched": [str(s)[:64] for s in list(c.get("matched") or [])[:12]],
            "duration_gaps": [str(s)[:64] for s in list(c.get("duration_gaps") or [])[:12]],
            "required_matches": int(c.get("required_matches") or 0),
        }
        for c in list(skill_candidates)[:MAX_CANDIDATES_PER_BATCH]
    ]
    compact_boards = {
        str(ats)[:32]: sorted({str(slug)[:64] for slug in slugs if slug})[:24]
        for ats, slugs in new_boards.items()
    }
    seen_gd: set[tuple[str, str]] = set()
    compact_gd: list[StagedGlassdoorSample] = []
    for sample in glassdoor_samples:
        comp = str(sample.get("company") or "").strip()[:128]
        url = str(sample.get("url") or "").strip()[:512]
        if not comp or not url:
            continue
        key = (comp.casefold(), url)
        if key in seen_gd:
            continue
        seen_gd.add(key)
        compact_gd.append({
            "company": comp,
            "url": url,
            "source": str(sample.get("source") or "")[:40],
            "posting_board": str(sample.get("posting_board") or "")[:64],
        })
        if len(compact_gd) >= MAX_GLASSDOOR_SAMPLES_PER_BATCH:
            break

    batches[str(batch_index)] = {
        "batch_index": int(batch_index),
        "batch_total": int(batch_total),
        "recorded_at": now_iso,
        "fetched_count": int(fetched_count),
        "unique_count": int(unique_count),
        "duplicates": int(duplicates),
        "malformed": int(malformed),
        "best_fit": round(float(best_fit), 2) if best_fit is not None else None,
        "salary_counts": {str(k): int(v) for k, v in salary_counts.items()},
        "budget_exceeded": bool(budget_exceeded),
        "health": _compact_health(health),
        "sources": compact_sources,
        "reasons": {str(k)[:120]: int(v) for k, v in reasons.items()},
        "rate_limit_stats": {str(k)[:120]: int(v) for k, v in rate_limit_stats.items()},
        "filter_misses": _compact_near_misses(filter_misses),
        "fit_misses": _compact_near_misses(fit_misses),
        "title_misses": _compact_near_misses(title_misses),
        "low_fit_misses": _compact_near_misses(low_fit_misses),
        "description_candidates": compact_desc,
        "skill_candidates": compact_skills,
        "new_boards": compact_boards,
        "career_page_matches": {str(k)[:512]: int(v) for k, v in career_page_matches.items()},
        "glassdoor_samples": compact_gd,
    }
    week["expected_total"] = int(batch_total)
    week["batches"] = batches
    week.pop("finalized_at", None)
    weeks_map[week_id] = week
    return {
        "schema_version": AUDIT_STAGING_SCHEMA_VERSION,
        "updated_at": now_iso,
        "weeks": weeks_map,
    }


def _merge_health_entry(target: dict[str, Any], incoming: Mapping[str, Any]) -> None:
    target["jobs"] = int(target["jobs"]) + int(incoming.get("jobs") or 0)
    target["errors"] = int(target["errors"]) + int(incoming.get("errors") or 0)
    inc_status = str(incoming.get("collection_status") or "complete")
    cur_status = str(target["collection_status"])
    if cur_status != inc_status:
        if "partial" in (cur_status, inc_status) or (
            {cur_status, inc_status} == {"complete", "unavailable"}
        ):
            target["collection_status"] = "partial"
        elif inc_status == "unavailable":
            target["collection_status"] = "unavailable"
    inc_desc = incoming.get("description_counts")
    if isinstance(inc_desc, Mapping):
        for k in ("description", "title_location_only", "missing"):
            target["description_counts"][k] = int(target["description_counts"][k]) + int(inc_desc.get(k, 0))
    for field in ("failure_counts", "pagination_stops"):
        inc_map = incoming.get(field)
        if isinstance(inc_map, Mapping):
            for k, v in inc_map.items():
                target[field][str(k)] = int(target[field].get(str(k), 0)) + int(v)


def _dedup_near_misses(rows: list[StagedNearMiss], limit: int = 10) -> list[StagedNearMiss]:
    best: dict[tuple[str, str, str], StagedNearMiss] = {}
    for row in rows:
        key = (row["company"].casefold(), row["title"].casefold(), row["url"])
        prev = best.get(key)
        score = row["lexical_percent"] if row["fit_percent"] is None else row["fit_percent"]
        prev_score = (
            -1.0
            if prev is None
            else (prev["lexical_percent"] if prev["fit_percent"] is None else prev["fit_percent"])
        )
        if prev is None or score > prev_score:
            best[key] = row
    return sorted(
        best.values(),
        key=lambda item: -(item["lexical_percent"] if item["fit_percent"] is None else item["fit_percent"]),
    )[:limit]


def merge_audit_week(
    state: Mapping[str, Any],
    week_id: str,
    *,
    expected_total: int = DEFAULT_AUDIT_BATCH_TOTAL,
) -> MergedAuditWeek:
    """Merge all staged collect batches for ``week_id`` into a single weekly payload."""
    weeks = state.get("weeks")
    week = weeks.get(week_id) if isinstance(weeks, Mapping) else None
    week_map: Mapping[str, Any] = week if isinstance(week, Mapping) else {}
    exp_total = int(week_map.get("expected_total") or expected_total)
    if week_map.get("finalized_at"):
        return {
            "week_id": week_id,
            "already_finalized": True,
            "expected_total": exp_total,
            "completed_batches": [],
            "missing_batches": [],
            "budget_exceeded_batches": [],
            "is_degraded": False,
            "fetched_count": 0,
            "unique_count": 0,
            "duplicates": 0,
            "malformed": 0,
            "best_fit": None,
            "salary_counts": {"true": 0, "false": 0, "none": 0},
            "health": {},
            "sources": {},
            "reasons": Counter(),
            "rate_limit_stats": Counter(),
            "filter_misses": [],
            "fit_misses": [],
            "title_misses": [],
            "low_fit_misses": [],
            "description_candidates": [],
            "skill_candidates": [],
            "new_boards": {},
            "career_page_matches": {},
            "glassdoor_samples": [],
        }

    batches = week_map.get("batches")
    batch_map: Mapping[str, Any] = batches if isinstance(batches, Mapping) else {}
    completed: list[int] = []
    budget_exceeded_batches: list[int] = []
    fetched_count = 0
    unique_count = 0
    duplicates = 0
    malformed = 0
    best_fit: float | None = None
    salary_counts = {"true": 0, "false": 0, "none": 0}
    health: dict[str, dict[str, Any]] = {}
    sources: dict[str, StagedSourceFunnel] = {}
    reasons: Counter[str] = Counter()
    rate_limit_stats: Counter[str] = Counter()
    filter_misses: list[StagedNearMiss] = []
    fit_misses: list[StagedNearMiss] = []
    title_misses: list[StagedNearMiss] = []
    low_fit_misses: list[StagedNearMiss] = []
    desc_seen: set[tuple[str, str, str]] = set()
    description_candidates: list[StagedDescriptionCandidate] = []
    skill_seen: set[tuple[str, str, str]] = set()
    skill_candidates: list[StagedSkillCandidate] = []
    boards_sets: dict[str, set[str]] = {}
    career_page_matches: dict[str, int] = {}
    gd_seen: set[tuple[str, str]] = set()
    glassdoor_samples: list[StagedGlassdoorSample] = []

    for key in sorted(batch_map, key=lambda k: int(k) if str(k).isdigit() else 999):
        b = batch_map[key]
        if not isinstance(b, Mapping):
            continue
        b_idx = int(b.get("batch_index") or 0)
        if b_idx >= 1:
            completed.append(b_idx)
        if b.get("budget_exceeded"):
            budget_exceeded_batches.append(b_idx)
        fetched_count += int(b.get("fetched_count") or 0)
        unique_count += int(b.get("unique_count") or 0)
        duplicates += int(b.get("duplicates") or 0)
        malformed += int(b.get("malformed") or 0)
        b_best = b.get("best_fit")
        if isinstance(b_best, int | float) and (best_fit is None or float(b_best) > best_fit):
            best_fit = float(b_best)
        b_sal = b.get("salary_counts")
        if isinstance(b_sal, Mapping):
            for sk in ("true", "false", "none"):
                salary_counts[sk] += int(b_sal.get(sk, 0))
        b_health = b.get("health")
        if isinstance(b_health, Mapping):
            for label, metrics in b_health.items():
                if not isinstance(metrics, Mapping):
                    continue
                if label not in health:
                    health[label] = {
                        "jobs": 0,
                        "errors": 0,
                        "collection_status": str(metrics.get("collection_status") or "complete"),
                        "description_counts": {"description": 0, "title_location_only": 0, "missing": 0},
                        "failure_counts": {},
                        "pagination_stops": {},
                    }
                _merge_health_entry(health[label], metrics)
        b_sources = b.get("sources")
        if isinstance(b_sources, Mapping):
            for label, funnel in b_sources.items():
                if not isinstance(funnel, Mapping):
                    continue
                cur = sources.setdefault(
                    label, {"fetched": 0, "unique": 0, "recent": 0, "mandatory": 0, "eligible": 0},
                )
                cur["fetched"] += int(funnel.get("fetched", 0))
                cur["unique"] += int(funnel.get("unique", 0))
                cur["recent"] += int(funnel.get("recent", 0))
                cur["mandatory"] += int(funnel.get("mandatory", 0))
                cur["eligible"] += int(funnel.get("eligible", 0))
        b_reasons = b.get("reasons")
        if isinstance(b_reasons, Mapping):
            for rk, rv in b_reasons.items():
                reasons[str(rk)] += int(rv)
        b_rl = b.get("rate_limit_stats")
        if isinstance(b_rl, Mapping):
            for rk, rv in b_rl.items():
                rate_limit_stats[str(rk)] += int(rv)
        for src_key, dest_list in (
            ("filter_misses", filter_misses),
            ("fit_misses", fit_misses),
            ("title_misses", title_misses),
            ("low_fit_misses", low_fit_misses),
        ):
            raw_list = b.get(src_key)
            if isinstance(raw_list, list):
                dest_list.extend(_compact_near_misses(item for item in raw_list if isinstance(item, Mapping)))
        raw_desc = b.get("description_candidates")
        if isinstance(raw_desc, list):
            for item in raw_desc:
                if not isinstance(item, Mapping):
                    continue
                dkey = (str(item.get("company") or ""), str(item.get("title") or ""), str(item.get("url") or ""))
                if dkey not in desc_seen:
                    desc_seen.add(dkey)
                    description_candidates.append({
                        "company": dkey[0],
                        "title": dkey[1],
                        "location": str(item.get("location") or ""),
                        "evidence": str(item.get("evidence") or ""),
                        "url": dkey[2],
                    })
        raw_skills = b.get("skill_candidates")
        if isinstance(raw_skills, list):
            for item in raw_skills:
                if not isinstance(item, Mapping):
                    continue
                skey = (str(item.get("company") or ""), str(item.get("title") or ""), str(item.get("url") or ""))
                if skey not in skill_seen:
                    skill_seen.add(skey)
                    skill_candidates.append({
                        "company": skey[0],
                        "title": skey[1],
                        "location": str(item.get("location") or ""),
                        "url": skey[2],
                        "matched": [str(s) for s in list(item.get("matched") or [])],
                        "duration_gaps": [str(s) for s in list(item.get("duration_gaps") or [])],
                        "required_matches": int(item.get("required_matches") or 0),
                    })
        raw_boards = b.get("new_boards")
        if isinstance(raw_boards, Mapping):
            for ats, slugs in raw_boards.items():
                if isinstance(slugs, list):
                    boards_sets.setdefault(str(ats), set()).update(str(s) for s in slugs if s)
        raw_cpm = b.get("career_page_matches")
        if isinstance(raw_cpm, Mapping):
            for url, cnt in raw_cpm.items():
                career_page_matches[str(url)] = career_page_matches.get(str(url), 0) + int(cnt)
        raw_gd = b.get("glassdoor_samples")
        if isinstance(raw_gd, list):
            for item in raw_gd:
                if not isinstance(item, Mapping):
                    continue
                comp = str(item.get("company") or "").strip()
                url = str(item.get("url") or "").strip()
                gkey = (comp.casefold(), url)
                if comp and url and gkey not in gd_seen:
                    gd_seen.add(gkey)
                    glassdoor_samples.append({
                        "company": comp,
                        "url": url,
                        "source": str(item.get("source") or ""),
                        "posting_board": str(item.get("posting_board") or ""),
                    })

    completed_sorted = sorted(set(completed))
    missing = [idx for idx in range(1, exp_total + 1) if idx not in completed_sorted]
    is_degraded = bool(missing) or bool(budget_exceeded_batches) or not completed_sorted
    skill_candidates.sort(key=lambda c: (-c["required_matches"], -len(c["matched"]), len(c["duration_gaps"])))

    return {
        "week_id": week_id,
        "already_finalized": False,
        "expected_total": exp_total,
        "completed_batches": completed_sorted,
        "missing_batches": missing,
        "budget_exceeded_batches": sorted(set(budget_exceeded_batches)),
        "is_degraded": is_degraded,
        "fetched_count": fetched_count,
        "unique_count": unique_count,
        "duplicates": duplicates,
        "malformed": malformed,
        "best_fit": best_fit,
        "salary_counts": salary_counts,
        "health": health,
        "sources": sources,
        "reasons": reasons,
        "rate_limit_stats": rate_limit_stats,
        "filter_misses": _dedup_near_misses(filter_misses),
        "fit_misses": _dedup_near_misses(fit_misses),
        "title_misses": _dedup_near_misses(title_misses),
        "low_fit_misses": _dedup_near_misses(low_fit_misses),
        "description_candidates": description_candidates[:10],
        "skill_candidates": skill_candidates[:10],
        "new_boards": {ats: sorted(slugs)[:12] for ats, slugs in boards_sets.items() if slugs},
        "career_page_matches": career_page_matches,
        "glassdoor_samples": glassdoor_samples,
    }


def mark_week_finalized(state: Mapping[str, Any], week_id: str, *, now: datetime | None = None) -> dict[str, Any]:
    """Mark ``week_id`` finalized and compact staged slices to prevent double-finalization."""
    now_iso = (now or datetime.now(UTC)).astimezone(UTC).isoformat()
    raw_weeks = state.get("weeks")
    weeks_map: dict[str, Any] = dict(raw_weeks) if isinstance(raw_weeks, Mapping) else {}
    existing = weeks_map.get(week_id)
    week = dict(existing) if isinstance(existing, Mapping) else {}
    existing_batches = week.get("batches")
    batch_keys = sorted(existing_batches.keys()) if isinstance(existing_batches, Mapping) else []
    weeks_map[week_id] = {
        "expected_total": int(week.get("expected_total") or DEFAULT_AUDIT_BATCH_TOTAL),
        "completed_batch_keys": batch_keys,
        "finalized_at": now_iso,
        "batches": {},
    }
    return {
        "schema_version": AUDIT_STAGING_SCHEMA_VERSION,
        "updated_at": now_iso,
        "weeks": weeks_map,
    }
