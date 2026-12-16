"""Atomic staggered batch staging and idempotent consolidated dispatch ledger."""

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

import matches_export

STAGING_PATH = Path("state/batch_staging.json")
STAGING_SCHEMA_VERSION = 1
DEFAULT_BATCH_TOTAL = 6
MAX_CANDIDATES_PER_BATCH = 200
CYCLE_RETENTION_DAYS = 3
_MAX_STAGING_BYTES = 5_000_000


class BatchCandidate(TypedDict):
    id: str
    title: str
    company: str
    location: str
    source: str
    url: str
    fit_percent: float
    salary_info: str | None
    salary_meets: bool | None
    matched_at: str
    description_excerpt: str
    schedule: str
    top_ats: list[str]
    missing: list[str]


class MergedDispatchPayload(TypedDict):
    cycle_ids: list[str]
    already_dispatched: bool
    expected_total: int
    completed_batches: list[int]
    missing_batches: list[int]
    budget_exceeded_batches: list[int]
    is_degraded: bool
    candidates: list[BatchCandidate]
    evaluated_gaps: list[dict[str, Any]]
    funnel: dict[str, int]
    by_source: Counter[str]
    matched_by_source: Counter[str]
    rejection_counts: Counter[str]
    demanded_skills: Counter[str]
    gap_skills: Counter[str]


def cycle_id_for(now: datetime | None = None) -> str:
    dt = (now or datetime.now(UTC)).astimezone(UTC)
    return dt.strftime("%Y-%m-%d")


def _default_staging() -> dict[str, Any]:
    return {
        "schema_version": STAGING_SCHEMA_VERSION,
        "updated_at": "",
        "cycles": {},
    }


def _quarantine_file(path: Path) -> None:
    quarantine = path.with_name(f"{path.name}.quarantine")
    try:
        quarantine.write_bytes(path.read_bytes())
    except OSError:
        return


def _validate_staging_path(target: Path) -> None:
    if target.is_symlink() or target.parent.is_symlink() or (target.parent.exists() and not target.parent.is_dir()):
        raise ValueError("Unsafe staging path")


def load_staging(path: Path | None = None) -> dict[str, Any]:
    """Load batch_staging.json, quarantining corrupt payloads instead of losing control plane."""
    target = path if path is not None else STAGING_PATH
    _validate_staging_path(target)
    try:
        st = target.lstat()
    except FileNotFoundError:
        return _default_staging()
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("Unsafe staging file type")
    try:
        raw = target.read_bytes()
        if len(raw) > _MAX_STAGING_BYTES:
            raise ValueError("Staging file exceeds size limit")
        loaded: object = json.loads(raw)
        if not isinstance(loaded, dict) or loaded.get("schema_version") not in (None, STAGING_SCHEMA_VERSION):
            raise ValueError("Invalid staging schema")
        cycles = loaded.get("cycles")
        if not isinstance(cycles, dict):
            raise ValueError("Invalid staging cycles map")
        return {
            "schema_version": STAGING_SCHEMA_VERSION,
            "updated_at": str(loaded.get("updated_at") or ""),
            "cycles": cycles,
        }
    except (OSError, ValueError, UnicodeDecodeError):
        _quarantine_file(target)
        return _default_staging()


def _prune_old_cycles(cycles: dict[str, Any], now: datetime) -> dict[str, Any]:
    cutoff_date = (now.astimezone(UTC) - timedelta(days=CYCLE_RETENTION_DAYS)).strftime("%Y-%m-%d")
    return {cid: cdata for cid, cdata in cycles.items() if isinstance(cid, str) and cid >= cutoff_date}


def save_staging(state: Mapping[str, Any], path: Path | None = None, *, now: datetime | None = None) -> None:
    """Persist batch_staging.json atomically with retention pruning."""
    target = path if path is not None else STAGING_PATH
    _validate_staging_path(target)
    now_utc = (now or datetime.now(UTC)).astimezone(UTC)
    cycles = _prune_old_cycles(dict(state.get("cycles") or {}), now_utc)
    payload = {
        "schema_version": STAGING_SCHEMA_VERSION,
        "updated_at": now_utc.isoformat(),
        "cycles": cycles,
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


def compact_candidate(cand: Mapping[str, Any]) -> BatchCandidate:
    """Keep strictly bounded, sanitized fields and never full raw descriptions."""
    raw_desc = str(cand.get("description_excerpt") or cand.get("description") or "")
    excerpt = matches_export.job_description_excerpt(raw_desc)
    salary_raw = cand.get("salary_info")
    salary_val = str(salary_raw)[:128] if isinstance(salary_raw, str) and salary_raw else None
    salary_meets_raw = cand.get("salary_meets")
    salary_meets_val = salary_meets_raw if isinstance(salary_meets_raw, bool) else None
    top_ats = [str(x)[:64] for x in (cand.get("top_ats") or [])[:5]]
    missing = [str(x)[:64] for x in (cand.get("missing") or [])[:5]]
    return BatchCandidate(
        id=str(cand["id"]),
        title=str(cand["title"])[:256],
        company=str(cand["company"])[:128],
        location=str(cand.get("location") or "")[:256],
        source=str(cand.get("source") or "Unknown")[:64],
        url=str(cand["url"])[:2048],
        fit_percent=float(cand["fit_percent"]),
        salary_info=salary_val,
        salary_meets=salary_meets_val,
        matched_at=str(cand.get("matched_at") or datetime.now(UTC).isoformat()),
        description_excerpt=excerpt,
        schedule=str(cand.get("schedule") or "")[:128],
        top_ats=top_ats,
        missing=missing,
    )


def record_batch_result(
    state: Mapping[str, Any],
    *,
    cycle_id: str,
    batch_index: int,
    batch_total: int,
    candidates: Iterable[Mapping[str, Any]],
    evaluated_gaps: Iterable[Mapping[str, Any]],
    funnel: Mapping[str, int],
    by_source: Mapping[str, int],
    matched_by_source: Mapping[str, int],
    rejection_counts: Mapping[str, int],
    demanded_skills: Mapping[str, int],
    gap_skills: Mapping[str, int],
    boards_checked: int,
    boards_failed: int,
    budget_exceeded: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Idempotently store one ingest batch under ``state['cycles'][cycle_id]['batches'][str(batch_index)]``."""
    now_iso = (now or datetime.now(UTC)).astimezone(UTC).isoformat()
    cycles_map: dict[str, Any] = dict(state.get("cycles") or {})
    cycle = dict(cycles_map.get(cycle_id) or {})
    batches = dict(cycle.get("batches") or {})

    dedup_cands: dict[str, BatchCandidate] = {}
    for raw_c in candidates:
        comp = compact_candidate(raw_c)
        prev = dedup_cands.get(comp["id"])
        if prev is None or comp["fit_percent"] > prev["fit_percent"]:
            dedup_cands[comp["id"]] = comp
    bounded_cands = sorted(
        dedup_cands.values(), key=lambda c: (c["fit_percent"], c["id"]), reverse=True,
    )[:MAX_CANDIDATES_PER_BATCH]

    clean_gaps: list[dict[str, Any]] = []
    for g in evaluated_gaps:
        clean_gaps.append({
            "hash": str(g.get("hash") or ""),
            "missing": [str(x)[:64] for x in (g.get("missing") or [])[:15]],
        })

    batches[str(batch_index)] = {
        "batch_index": int(batch_index),
        "batch_total": int(batch_total),
        "recorded_at": now_iso,
        "boards_checked": int(boards_checked),
        "boards_failed": int(boards_failed),
        "budget_exceeded": bool(budget_exceeded),
        "funnel": {str(k): int(v) for k, v in funnel.items()},
        "by_source": {str(k): int(v) for k, v in by_source.items()},
        "matched_by_source": {str(k): int(v) for k, v in matched_by_source.items()},
        "rejection_counts": {str(k): int(v) for k, v in rejection_counts.items()},
        "demanded_skills": {str(k): int(v) for k, v in demanded_skills.items()},
        "gap_skills": {str(k): int(v) for k, v in gap_skills.items()},
        "candidates": bounded_cands,
        "evaluated_gaps": clean_gaps,
    }
    cycle["expected_total"] = int(batch_total)
    cycle["batches"] = batches
    cycle.pop("dispatched_at", None)
    cycles_map[cycle_id] = cycle
    return {
        "schema_version": STAGING_SCHEMA_VERSION,
        "updated_at": now_iso,
        "cycles": cycles_map,
    }


def has_pending_staged_cycle(state: Mapping[str, Any], cycle_id: str) -> bool:
    """Return True if any cycle <= ``cycle_id`` has staged batches pending dispatch."""
    cycles = state.get("cycles") or {}
    if not isinstance(cycles, Mapping):
        return False
    for cid, cdata in cycles.items():
        if isinstance(cid, str) and cid <= cycle_id and isinstance(cdata, Mapping):
            if cdata.get("batches") and not cdata.get("dispatched_at"):
                return True
    return False


def merge_undispatched_cycles(
    state: Mapping[str, Any],
    cycle_id: str,
    *,
    expected_total: int = DEFAULT_BATCH_TOTAL,
) -> MergedDispatchPayload:
    """Merge current cycle and any trailing undispatched cycle into a deduplicated payload."""
    cycles = state.get("cycles") or {}
    target_ids: list[str] = []
    for cid in sorted(cycles.keys()):
        if cid <= cycle_id and not (cycles[cid] or {}).get("dispatched_at"):
            target_ids.append(cid)

    current_cycle = cycles.get(cycle_id) or {}
    if not target_ids and current_cycle.get("dispatched_at"):
        return MergedDispatchPayload(
            cycle_ids=[cycle_id],
            already_dispatched=True,
            expected_total=int(current_cycle.get("expected_total") or expected_total),
            completed_batches=[],
            missing_batches=[],
            budget_exceeded_batches=[],
            is_degraded=False,
            candidates=[],
            evaluated_gaps=[],
            funnel={"fetched": 0, "unique": 0, "passed_age": 0, "passed_mandatory": 0, "met_threshold": 0},
            by_source=Counter(),
            matched_by_source=Counter(),
            rejection_counts=Counter(),
            demanded_skills=Counter(),
            gap_skills=Counter(),
        )

    if cycle_id not in target_ids and current_cycle:
        target_ids.append(cycle_id)

    merged_cands: dict[str, BatchCandidate] = {}
    merged_gaps: dict[str, dict[str, Any]] = {}
    funnel: dict[str, int] = {
        "fetched": 0,
        "unique": 0,
        "passed_age": 0,
        "passed_mandatory": 0,
        "met_threshold": 0,
    }
    by_source: Counter[str] = Counter()
    matched_by_source: Counter[str] = Counter()
    rejection_counts: Counter[str] = Counter()
    demanded_skills: Counter[str] = Counter()
    gap_skills: Counter[str] = Counter()

    exp_total = int(current_cycle.get("expected_total") or expected_total)
    completed: list[int] = []
    budget_exceeded: list[int] = []

    for cid in target_ids:
        batches = (cycles.get(cid) or {}).get("batches") or {}
        for bkey, bdata in batches.items():
            if not isinstance(bdata, dict):
                continue
            b_idx = int(bdata.get("batch_index") or bkey)
            if cid == cycle_id:
                completed.append(b_idx)
                if bdata.get("budget_exceeded"):
                    budget_exceeded.append(b_idx)
            for fk in funnel:
                funnel[fk] += int((bdata.get("funnel") or {}).get(fk, 0))
            for k, v in (bdata.get("by_source") or {}).items():
                by_source[str(k)] += int(v)
            for k, v in (bdata.get("matched_by_source") or {}).items():
                matched_by_source[str(k)] += int(v)
            for k, v in (bdata.get("rejection_counts") or {}).items():
                rejection_counts[str(k)] += int(v)
            for k, v in (bdata.get("demanded_skills") or {}).items():
                demanded_skills[str(k)] += int(v)
            for k, v in (bdata.get("gap_skills") or {}).items():
                gap_skills[str(k)] += int(v)
            for raw_c in bdata.get("candidates") or []:
                comp = compact_candidate(raw_c)
                prev = merged_cands.get(comp["id"])
                if prev is None or comp["fit_percent"] > prev["fit_percent"]:
                    merged_cands[comp["id"]] = comp
            for gap in bdata.get("evaluated_gaps") or []:
                gh = str(gap.get("hash") or "")
                if gh and gh not in merged_gaps:
                    merged_gaps[gh] = dict(gap)

    funnel["met_threshold"] = max(funnel["met_threshold"], len(merged_cands))
    funnel["passed_mandatory"] = max(funnel["passed_mandatory"], funnel["met_threshold"])
    funnel["passed_age"] = max(funnel["passed_age"], funnel["passed_mandatory"])
    funnel["unique"] = max(funnel["unique"], funnel["passed_age"])
    funnel["fetched"] = max(funnel["fetched"], funnel["unique"])

    completed_sorted = sorted(set(completed))
    missing = [i for i in range(1, exp_total + 1) if i not in completed_sorted]
    budget_sorted = sorted(set(budget_exceeded))
    is_degraded = bool(missing or budget_sorted)

    return MergedDispatchPayload(
        cycle_ids=target_ids,
        already_dispatched=False,
        expected_total=exp_total,
        completed_batches=completed_sorted,
        missing_batches=missing,
        budget_exceeded_batches=budget_sorted,
        is_degraded=is_degraded,
        candidates=list(merged_cands.values()),
        evaluated_gaps=list(merged_gaps.values()),
        funnel=funnel,
        by_source=by_source,
        matched_by_source=matched_by_source,
        rejection_counts=rejection_counts,
        demanded_skills=demanded_skills,
        gap_skills=gap_skills,
    )


def mark_cycles_dispatched(
    state: Mapping[str, Any],
    cycle_ids: Iterable[str],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Mark cycles as dispatched and strip staged candidate arrays to keep Git state small."""
    now_iso = (now or datetime.now(UTC)).astimezone(UTC).isoformat()
    cycles = {cid: dict(cdata) for cid, cdata in (state.get("cycles") or {}).items()}
    for cid in cycle_ids:
        if cid not in cycles:
            continue
        cycle = dict(cycles[cid])
        cycle["dispatched_at"] = now_iso
        cleaned_batches: dict[str, Any] = {}
        for bkey, bdata in (cycle.get("batches") or {}).items():
            if not isinstance(bdata, dict):
                continue
            compact_b = dict(bdata)
            compact_b["candidates_count"] = len(compact_b.pop("candidates", []))
            compact_b["gaps_count"] = len(compact_b.pop("evaluated_gaps", []))
            cleaned_batches[bkey] = compact_b
        cycle["batches"] = cleaned_batches
        cycles[cid] = cycle
    return {
        "schema_version": STAGING_SCHEMA_VERSION,
        "updated_at": now_iso,
        "cycles": cycles,
    }
