"""Compare title lists offline using one frozen set of collected postings."""

import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import config as cfg
import job_monitor as monitor


def read_titles(path: Path) -> list[str]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(value, dict):
        value = value.get("target_titles")
    if not isinstance(value, list) or not all(isinstance(title, str) and title.strip() for title in value):
        raise ValueError("The proposed titles must be a JSON list of non-empty strings or a target_titles object.")
    return list(dict.fromkeys(title.strip().lower() for title in value))


def read_snapshot(path: Path) -> tuple[datetime, list[dict]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("captured_at"), str):
        raise ValueError("The snapshot must have a captured_at timestamp and a postings list.")
    now = datetime.fromisoformat(data["captured_at"])
    if now.tzinfo is None:
        raise ValueError("captured_at must include a time zone.")
    jobs = data.get("postings")
    if not isinstance(jobs, list) or not all(isinstance(job, dict) for job in jobs):
        raise ValueError("postings must be a list of posting objects.")
    for index, job in enumerate(jobs, 1):
        value = job.get("published_dt")
        if value is not None:
            if not isinstance(value, str):
                raise ValueError(f"Posting {index}: published_dt must be an ISO timestamp or null.")
            job["published_dt"] = datetime.fromisoformat(value)
    return now, jobs


def compare_titles(
    jobs: list[dict], proposed: list[str], *, target_region: str | None, now: datetime,
) -> dict[str, Any]:
    baseline = cfg.TITLE_KEYWORDS
    proposed = list(dict.fromkeys(title.strip().lower() for title in proposed if title.strip()))
    runs: dict[str, dict[str, monitor.PostingAssessment]] = {}
    metrics: dict[str, dict[str, Any]] = {}
    try:
        for name, titles in (("baseline", baseline), ("proposed", proposed)):
            cfg.TITLE_KEYWORDS = titles
            postings, duplicates, incomplete = monitor.assess_unique_postings(
                jobs, resume_text=cfg.RESUME_PROFILE_TEXT, target_region=target_region, now=now,
            )
            runs[name] = postings
            scored = [posting.fit["fit_percent"] for posting in postings.values() if posting.fit is not None]
            metrics[name] = {
                "title_count": len(titles), "unique_complete": len(postings), "duplicates": duplicates,
                "incomplete": incomplete, "passed_age": sum(posting.recent for posting in postings.values()),
                "scored": len(scored), "met_threshold": sum(score >= cfg.MIN_FIT_PERCENT for score in scored),
                "rejections": dict(sorted(Counter(
                    posting.info if posting.recent else "Outside age window"
                    for posting in postings.values() if not posting.mandatory
                ).items())),
            }
    finally:
        cfg.TITLE_KEYWORDS = baseline

    def changes(before: str, after: str) -> list[dict[str, Any]]:
        return [
            {"posting_key": key, "company": item.company, "title": item.title, "url": item.url,
             "previous_rejection": runs[before][key].info, "fit_percent": item.fit["fit_percent"]}
            for key, item in runs[after].items() if item.fit is not None and runs[before][key].fit is None
        ]

    return {
        "captured_at": now.isoformat(), "snapshot_postings": len(jobs), "threshold": cfg.MIN_FIT_PERCENT,
        **metrics, "newly_scored": changes("baseline", "proposed"), "no_longer_scored": changes("proposed", "baseline"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--proposed-titles", type=Path, required=True)
    args = parser.parse_args()
    try:
        if not args.profile.is_file():
            raise ValueError("The supplied profile file does not exist.")
        now, jobs = read_snapshot(args.snapshot)
        proposed = read_titles(args.proposed_titles)
        profile = cfg.load_runtime_profile(str(args.profile))
        result = compare_titles(jobs, proposed, target_region=profile.get("target_region"), now=now)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
