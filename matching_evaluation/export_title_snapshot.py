"""Opt in to a local capture of public listings for offline title replay."""

import argparse
import json
import os
from collections import Counter
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, TypedDict

import config as cfg
import job_monitor as monitor

_POSTING_TEXT = ("company", "title", "location", "url", "description", "source", "posting_board")
_EXCLUDED = {
    "LinkedIn": "Unofficial guest endpoints are outside capture scope.",
    "Gupy": "Unofficial portal scraping is outside capture scope.",
    "Workday": "Internal Workday endpoints are outside capture scope.",
}
_REPO = Path(__file__).resolve().parents[1]

type SourceTask = tuple[str, Callable[..., monitor.SourceJobs], tuple[str, ...]]
type PostingValue = str | int | bool | None


class SourceCoverage(TypedDict):
    tasks: int
    jobs: int
    errors: int
    pages: int
    valid_listings: int
    collection_status: Literal["complete", "partial", "unavailable"]
    description_counts: dict[str, int]
    failure_counts: dict[str, int]
    pagination_stops: dict[str, int]


def _source_tasks() -> list[SourceTask]:
    # Use built-in boards only, never profile-derived companies or search terms.
    boards = (
        ("Greenhouse", monitor.fetch_greenhouse, cfg.GREENHOUSE_COMPANIES),
        ("Lever", monitor.fetch_lever, cfg.LEVER_COMPANIES),
        ("Ashby", monitor.fetch_ashby, cfg.ASHBY_COMPANIES),
        ("SmartRecruiters", monitor.fetch_smartrecruiters, cfg.SMARTRECRUITERS_COMPANIES),
    )
    tasks: list[SourceTask] = [(label, fetch, (slug,)) for label, fetch, slugs in boards for slug in slugs]
    tasks.extend([
        ("RemoteOK", monitor.fetch_remoteok, ()),
        ("WeWorkRemotely", monitor.fetch_weworkremotely, ()),
        ("Jobicy LATAM", monitor.fetch_jobicy, ()),
        ("Remotive (USD)", monitor.fetch_remotive, ()),
        ("Himalayas (USD)", monitor.fetch_himalayas, ()),
    ])
    return tasks


def _collect() -> tuple[list[dict[str, object]], dict[str, SourceCoverage]]:
    postings: list[dict[str, object]] = []
    coverage: dict[str, SourceCoverage] = {}
    with ThreadPoolExecutor(max_workers=cfg.MAX_WORKERS) as pool:
        tasks = [(label, pool.submit(fetch, *args)) for label, fetch, args in _source_tasks()]
        # Preserve declaration order even when collectors finish in another order.
        for label, task in tasks:
            metrics = coverage.setdefault(label, {
                "tasks": 0, "jobs": 0, "errors": 0, "pages": 0, "valid_listings": 0,
                "collection_status": "complete", "failure_counts": {}, "pagination_stops": {},
                "description_counts": {"description": 0, "title_location_only": 0, "missing": 0},
            })
            metrics["tasks"] += 1
            try:
                rows = task.result()
            except Exception:
                rows = monitor.SourceJobs()
                rows.fail("task_error")
            for job in rows:
                description = job.get("description")
                kind = "missing"
                if isinstance(description, str) and description.strip():
                    kind = "title_location_only" if label == "SmartRecruiters" else rows.description_kinds.get(
                        id(job), "description",
                    )
                metrics["description_counts"][kind] += 1
            postings.extend(rows)
            metrics["jobs"] += len(rows)
            metrics["errors"] += rows.errors
            metrics["pages"] += rows.pages
            metrics["valid_listings"] += rows.valid_listings
            failures = rows.failure_counts.copy()
            if unknown := rows.errors - sum(failures.values()):
                failures["unknown"] += unknown
            stops = rows.pagination_stops.copy()
            if rows.query_stops:
                stops.update(rows.query_stops.values())
            elif rows.pagination_stop:
                stops.setdefault(rows.pagination_stop, 1)
            metrics["failure_counts"] = dict(Counter(metrics["failure_counts"]) + failures)
            metrics["pagination_stops"] = dict(Counter(metrics["pagination_stops"]) + stops)
    for metrics in coverage.values():
        if monitor._INCOMPLETE_STOPS.intersection(metrics["pagination_stops"]):
            metrics["collection_status"] = "partial"
        elif metrics["errors"]:
            metrics["collection_status"] = "partial" if metrics["jobs"] or metrics["valid_listings"] else "unavailable"
    return postings, coverage


def _posting_row(job: Mapping[str, object]) -> dict[str, PostingValue]:
    row: dict[str, PostingValue] = {key: value for key in _POSTING_TEXT if isinstance(value := job.get(key), str)}
    posting_id = job.get("posting_id")
    if isinstance(posting_id, str) or type(posting_id) is int:
        row["posting_id"] = posting_id
    if "generic_url" in job:
        row["generic_url"] = bool(job["generic_url"])
    published = job.get("published_dt")
    if published is not None and not isinstance(published, datetime):
        raise ValueError("Collector published_dt must be a datetime or null.")
    row["published_dt"] = published.isoformat() if published is not None else None
    return row


def _private_open(path: str, flags: int) -> int:
    return os.open(path, flags, 0o600)


def export_snapshot(profile: Path, output: Path) -> None:
    # Validate that the intended replay profile exists, without loading its runtime settings or sidecars.
    try:
        valid_profile = isinstance(json.loads(profile.read_text(encoding="utf-8")), dict)
    except (ValueError, RecursionError):
        valid_profile = False
    if not valid_profile:
        raise ValueError("The replay profile must be a JSON object.")
    if output.exists() or output.is_symlink():
        raise FileExistsError("Snapshot output already exists.")
    destination = output.parent.resolve() / output.name
    if {".git", "state"}.intersection(destination.parts) or destination == _REPO / cfg.SEEN_JOBS_PATH:
        raise ValueError("Snapshot output cannot be in Git metadata or repository state.")
    if not destination.parent.is_dir():
        raise ValueError("Snapshot output directory must already exist.")

    jobs, coverage = _collect()
    captured_at = datetime.now(UTC)
    snapshot = {
        "captured_at": captured_at.isoformat(),
        "capture_scope": {
            "mode": "public_listings_only",
            "notes": "Built-in boards and feeds only, with existing collector limits. Not full monitor coverage.",
            "excluded_sources": {
                label: {"status": "excluded", "reason": reason} for label, reason in _EXCLUDED.items()
            },
        },
        "coverage": coverage,
        "postings": [_posting_row(job) for job in jobs],
    }
    payload = json.dumps(snapshot, indent=2) + "\n"
    with open(destination, "x", encoding="utf-8", opener=_private_open) as handle:
        handle.write(payload)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true", required=True, help="Opt in to public listing requests.")
    parser.add_argument(
        "--profile", type=Path, required=True, help="Local replay profile; not used in listing requests.",
    )
    parser.add_argument("--output", type=Path, required=True, help="New private snapshot file; never overwritten.")
    args = parser.parse_args()
    try:
        export_snapshot(args.profile, args.output)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
