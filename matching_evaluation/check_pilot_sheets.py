"""Validate local pilot sheets before opening scores. Never modify inputs."""

import argparse
import csv
import itertools
import json
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

from evaluate import HERE, Jobs, Labels, inputs, normalize, production_job_hash, rows

COLLECTION_FIELDS = "job_id company_group original_posting_id source published_at collected_at date_basis split notes"
REVIEWER_FIELDS = "reviewer_id profile_id job_id eligible relevance reason"


def iso_date(value: str) -> date:
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("Expected a date in YYYY-MM-DD format")
    return parsed


def check_collection(path: Path, jobs: Jobs, cutoff: date, errors: list[str]) -> dict[str, list[list[str]]]:
    seen: set[str] = set()
    originals: dict[str, list[str]] = defaultdict(list)
    group_titles: dict[tuple[str, str], list[str]] = defaultdict(list)
    identities: dict[str, list[str]] = defaultdict(list)
    for row in rows(path, COLLECTION_FIELDS):
        job_id = row["job_id"]
        if job_id in seen or job_id not in jobs:
            errors.append(f"Collection: duplicate or unknown job ID {job_id!r}")
            continue
        seen.add(job_id)
        job = jobs[job_id]
        for field in ("company_group", "source", "split"):
            if row[field] != job[field]:
                errors.append(f"Collection: {job_id} has a different {field} than jobs.csv")
        try:
            collected = iso_date(row["collected_at"])
            published = iso_date(row["published_at"]) if row["published_at"] else None
        except ValueError:
            errors.append(f"Collection: {job_id} has invalid dates; use YYYY-MM-DD in UTC")
        else:
            basis = row["date_basis"]
            if published is not None and published > collected:
                errors.append(f"Collection: {job_id} was published after its collection date")
            if basis == "published" and published is not None:
                expected = "calibration" if published <= cutoff else "holdout"
                if job["split"] != expected:
                    errors.append(f"Collection: {job_id} falls in {expected} based on its publication date")
            elif basis == "collected" and published is None:
                if job["split"] != "calibration" or collected > cutoff:
                    errors.append(f"Collection: {job_id} has no verified date for the selected temporal split")
            else:
                errors.append(f"Collection: {job_id} has inconsistent date_basis and published_at")
        if row["original_posting_id"]:
            originals[row["original_posting_id"]].append(job_id)
        group_titles[normalize(job["company_group"]), normalize(job["title"])].append(job_id)
        identities[production_job_hash(job["company"], job["title"])].append(job_id)
    errors.extend(f"Collection: missing job ID {job_id}" for job_id in sorted(jobs.keys() - seen))
    return {
        name: sorted(sorted(ids) for ids in groups.values() if len(ids) > 1)
        for name, groups in (
            ("repeated_original_ids", originals), ("same_company_and_title", group_titles),
            ("same_production_identity", identities),
        )
    }


def read_reviewer(path: Path, expected: set[tuple[str, str]], errors: list[str]) -> tuple[str, Labels]:
    sheet = rows(path, REVIEWER_FIELDS)
    reviewer = sheet[0]["reviewer_id"]
    if not reviewer or any(row["reviewer_id"] != reviewer for row in sheet):
        errors.append(f"{path.name}: use one nonempty reviewer_id per sheet")
    labels: Labels = {}
    for row in sheet:
        pair = row["profile_id"], row["job_id"]
        if pair not in expected or pair in labels or not row["reason"]:
            errors.append(f"{path.name}: unknown or duplicate pair, or missing reason: {pair}")
        elif row["eligible"] == "0" and not row["relevance"]:
            labels[pair] = None
        elif row["eligible"] == "1" and row["relevance"] in {"0", "1", "2"}:
            labels[pair] = int(row["relevance"])
        else:
            errors.append(f"{path.name}: invalid eligibility or relevance for {pair}")
    errors.extend(f"{path.name}: missing valid label for {pair}" for pair in sorted(expected - labels.keys()))
    return reviewer, labels


def agreement(first: Labels, second: Labels) -> dict[str, Any]:
    eligibility_disagreements = 0
    eligible_pairs = equal_grades = 0
    extreme_disagreements: list[tuple[str, str]] = []
    shared_pairs = sorted(first.keys() & second.keys())
    for pair in shared_pairs:
        a, b = first[pair], second[pair]
        if (a is None) != (b is None):
            eligibility_disagreements += 1
        if a is not None and b is not None:
            eligible_pairs += 1
            equal_grades += a == b
            if {a, b} == {0, 2}:
                extreme_disagreements.append(pair)
    return dict(shared_pairs=len(shared_pairs), eligibility_disagreements=eligibility_disagreements,
                jointly_eligible_pairs=eligible_pairs, same_relevance=equal_grades,
                relevance_agreement=equal_grades / eligible_pairs if eligible_pairs else None,
                extreme_disagreements=extreme_disagreements)


def preflight(
    profiles_path: Path, jobs_path: Path, labels_path: Path, collection_path: Path,
    reviewer_paths: list[Path], cutoff: date,
) -> dict[str, Any]:
    profiles, jobs, labels = inputs(profiles_path, jobs_path, labels_path)
    expected = set(itertools.product(profiles, jobs))
    errors = [f"Final labels: missing pair {pair}" for pair in sorted(expected - labels.keys())]
    warnings = check_collection(collection_path, jobs, cutoff, errors)
    reviewers: dict[str, Labels] = {}
    for path in reviewer_paths:
        reviewer, original_labels = read_reviewer(path, expected, errors)
        if reviewer in reviewers:
            errors.append(f"Duplicate reviewer ID {reviewer!r}")
        else:
            reviewers[reviewer] = original_labels
    comparisons = [dict(reviewers=[first, second], **agreement(reviewers[first], reviewers[second]))
                   for first, second in itertools.combinations(sorted(reviewers), 2)] if not errors else []
    return dict(valid=not errors, cutoff=cutoff.isoformat(), expected_pairs=len(expected), errors=errors,
                possible_reposts=warnings, reviewer_agreement=comparisons)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profiles", type=Path, default=HERE / "profiles.json")
    for name in ("jobs", "labels", "collection"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--reviewer", type=Path, action="append", required=True, help="Repeat for each reviewer sheet")
    parser.add_argument("--cutoff", required=True, help="Last calibration date (YYYY-MM-DD, UTC)")
    args = parser.parse_args()
    try:
        report = preflight(args.profiles, args.jobs, args.labels, args.collection, args.reviewer, iso_date(args.cutoff))
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["valid"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
