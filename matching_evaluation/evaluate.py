"""Offline ranking pilot using a frozen scoring baseline."""

import argparse
import csv
import hashlib
import json
import math
import unicodedata
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import frozen_baseline

HERE = Path(__file__).resolve().parent
COMMIT = frozen_baseline.SOURCE_COMMIT
SPLITS = ("calibration", "holdout")
SCORING_MODES = ("baseline", "unscaled_lexical")


def load_engine(repo: Path | None = None) -> tuple[
    SimpleNamespace, dict[str, Any], frozen_baseline.LexicalScorer, frozen_baseline.LexicalScorer
]:
    """Build an isolated engine. The compatibility argument `repo` is ignored."""
    config = SimpleNamespace(
        MIN_FIT_PERCENT=frozen_baseline.MIN_FIT_PERCENT, USER_EXPERIENCE_YEARS={}, NETWORK_CONNECTIONS={},
    )

    def evaluate_job_fit(
        title: str, description: str | None, *, resume_text: str | None = None,
    ) -> dict[str, float | list[str]]:
        return frozen_baseline.evaluate_job_fit(
            title, description, resume_text=resume_text, experience_years=config.USER_EXPERIENCE_YEARS,
            lexical_scorer=engine["compute_lexical_overlap"],
        )

    def job_rank_key(fit_percent: float, company: str) -> tuple[float, int]:
        return frozen_baseline.job_rank_key(fit_percent, company, referrals=config.NETWORK_CONNECTIONS)

    def unscaled_lexical_overlap(first: str, second: str) -> float:
        return frozen_baseline.compute_lexical_overlap(first, second, multiplier=1.0)

    baseline = frozen_baseline.compute_lexical_overlap
    engine: dict[str, Any] = {
        "compute_lexical_overlap": baseline,
        "evaluate_job_fit": evaluate_job_fit,
        "job_rank_key": job_rank_key,
        "lexical_posting_text": frozen_baseline.lexical_posting_text,
    }
    return config, engine, baseline, unscaled_lexical_overlap


def rows(path: Path, fields: str) -> list[dict[str, str]]:
    header = fields.split()
    data: list[dict[str, str]] = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        if next(reader, None) != header:
            raise ValueError(f"Incorrect header in {path}; expected: {fields}")
        for line in reader:
            if not line:
                continue
            if len(line) != len(header):
                raise ValueError(f"Malformed CSV: {path}:{reader.line_num}")
            data.append(dict(zip(header, (value.strip() for value in line), strict=True)))
    if not data:
        raise ValueError(f"Empty or malformed CSV: {path}")
    return data


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


type Profiles = dict[str, dict[str, Any]]
type Jobs = dict[str, dict[str, str]]
type Labels = dict[tuple[str, str], int | None]
type Ranking = list[tuple[str, float, int]]


def inputs(profiles_path: Path, jobs_path: Path, labels_path: Path) -> tuple[Profiles, Jobs, Labels]:
    profiles = json.loads(profiles_path.read_text(encoding="utf-8"))
    if not isinstance(profiles, dict) or not profiles:
        raise ValueError("Provide fictional profiles in the JSON file")
    for name, profile in profiles.items():
        if not name or not isinstance(profile, dict) or not isinstance(profile.get("resume_text"), str):
            raise ValueError(f"Invalid profile: {name}")
        for field in ("experience", "referrals"):
            counts = profile.get(field, {})
            if not isinstance(counts, dict) or any(
                not key.strip() or type(value) is not int or value < 0 for key, value in counts.items()
            ):
                raise ValueError(f"{name}: {field} must map names to nonnegative integers")
    jobs: Jobs = {}
    companies: dict[str, str] = {}
    descriptions: set[tuple[str, str]] = set()
    for job in rows(jobs_path, "job_id split company_group company source language title description"):
        job_id, split = job["job_id"], job["split"]
        if not all(job.values()) or job_id in jobs or split not in SPLITS or job["language"] not in {"en", "pt", "es"}:
            raise ValueError(f"Duplicate, incomplete, or invalid job posting: {job_id}")
        company = normalize(job["company_group"])
        if companies.setdefault(company, split) != split:
            raise ValueError(f"Company appears in both splits: {company}")
        fingerprint = (normalize(job["title"]), normalize(job["description"]))
        if fingerprint in descriptions:
            raise ValueError(f"Duplicate job posting: {job_id}")
        descriptions.add(fingerprint)
        jobs[job_id] = job
    labels: Labels = {}
    for row in rows(labels_path, "profile_id job_id eligible relevance reason"):
        pair = row["profile_id"], row["job_id"]
        if pair in labels or pair[0] not in profiles or pair[1] not in jobs or not row["reason"]:
            raise ValueError(f"Duplicate label, unknown profile or job, or missing reason: {pair}")
        eligible, label = row["eligible"], row["relevance"]
        if eligible == "0" and not label:
            labels[pair] = None
        elif eligible == "1" and label in {"0", "1", "2"}:
            labels[pair] = int(label)
        else:
            raise ValueError(f"Use eligible=0 with no relevance grade or eligible=1 with a grade of 0, 1, or 2: {pair}")
    return profiles, jobs, labels


def dcg(grades: list[int], k: int = 10) -> float:
    return sum((2 ** grade - 1) / math.log2(rank + 2) for rank, grade in enumerate(grades[:k]))


def alert_metrics(grades: list[int]) -> dict[str, Any]:
    irrelevant = grades.count(0)
    return dict(volume=len(grades), irrelevant=irrelevant, relevant=grades.count(2),
                irrelevant_rate=irrelevant / len(grades) if grades else None)


def metrics(ranking: Ranking, threshold: float, baseline_volume: int) -> dict[str, Any]:
    grades = [grade for _, _, grade in ranking]
    ideal = dcg(sorted(grades, reverse=True))
    return dict(
        eligible=len(grades), relevant_available=grades.count(2),
        ndcg10=dcg(grades) / ideal if ideal else None,
        precision5=grades[:5].count(2) / 5,
        precision10=grades[:10].count(2) / 10,
        threshold=alert_metrics([grade for _, score, grade in ranking if score >= threshold]),
        matched_volume=alert_metrics(grades[:baseline_volume]),
    )


def mean(values: list[float | None]) -> float | None:
    numeric = [value for value in values if value is not None]
    return sum(numeric) / len(numeric) if numeric and len(numeric) == len(values) else None


type RankedWithReferrals = list[tuple[str, float, int, int]]


def production_job_hash(company: str, title: str) -> str:
    # Match the frozen baseline's production identity normalization and JSON serialization.
    identity = tuple(
        " ".join("".join(c for c in unicodedata.normalize("NFKD", value.lower())
                         if not unicodedata.combining(c)).split())
        for value in (company, title)
    )
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()


def sort_ranking(ranking: RankedWithReferrals, jobs: Jobs, *, production_order: bool) -> None:
    ranking.sort(key=lambda item: item[0])  # Deterministic fallback if production identities coincide.
    if production_order:
        ranking.sort(key=lambda item: (
            item[1], item[3], production_job_hash(jobs[item[0]]["company"], jobs[item[0]]["title"]),
        ), reverse=True)
    else:
        ranking.sort(key=lambda item: (-item[1], -item[3], item[0]))


def boundary_tie(ranking: RankedWithReferrals, cutoff: int) -> dict[str, Any] | None:
    if not 0 < cutoff < len(ranking):
        return None
    included, excluded = ranking[cutoff - 1], ranking[cutoff]
    score, referrals = included[1], included[3]
    if (score, referrals) != (excluded[1], excluded[3]):
        return None
    group_size = sum((item[1], item[3]) == (score, referrals) for item in ranking)
    return dict(cutoff=cutoff, score=score, referrals=referrals, group_size=group_size,
                last_included=included[0], first_excluded=excluded[0])


def evaluate(
    repo: Path | None, profiles: Profiles, jobs: Jobs, labels: Labels, split: str, *,
    production_order: bool = False, include_ties: bool = False,
) -> dict[str, Any]:
    config, engine, baseline, variant = load_engine(repo)
    pool = sorted(job_id for job_id, job in jobs.items() if job["split"] == split)
    if not pool:
        raise ValueError(f"No job postings in the {split} split")
    missing = [(profile_id, job_id) for profile_id in profiles for job_id in pool if (profile_id, job_id) not in labels]
    if missing:
        raise ValueError(f"Missing {len(missing)} labels in the {split} split, for example: {missing[:3]}")
    report = {}
    threshold = config.MIN_FIT_PERCENT
    for profile_id, profile in profiles.items():
        config.USER_EXPERIENCE_YEARS = profile.get("experience", {})
        config.NETWORK_CONNECTIONS = profile.get("referrals", {})
        rankings: dict[str, Ranking] = {}
        details: dict[str, RankedWithReferrals] = {}
        for mode, lexical in zip(SCORING_MODES, (baseline, variant), strict=True):
            engine["compute_lexical_overlap"] = lexical
            ranked_with_referrals: RankedWithReferrals = []
            for job_id in pool:
                label = labels[profile_id, job_id]
                if label is None:
                    continue
                job = jobs[job_id]
                fit = engine["evaluate_job_fit"](job["title"], job["description"], resume_text=profile["resume_text"])
                score = fit["fit_percent"]
                referrals = engine["job_rank_key"](score, job["company"])[1]
                ranked_with_referrals.append((job_id, score, label, referrals))
            sort_ranking(ranked_with_referrals, jobs, production_order=production_order)
            details[mode] = ranked_with_referrals
            rankings[mode] = [(job_id, score, label) for job_id, score, label, _ in ranked_with_referrals]
        volume = sum(score >= threshold for _, score, _ in rankings["baseline"])
        report[profile_id] = {mode: metrics(ranking, threshold, volume) for mode, ranking in rankings.items()}
        if include_ties:
            for mode, ranking_details in details.items():
                report[profile_id][mode]["boundary_ties"] = {
                    "top_5": boundary_tie(ranking_details, 5),
                    "top_10": boundary_tie(ranking_details, 10),
                    "matched_volume": boundary_tie(ranking_details, volume),
                }
    averages: dict[str, dict[str, Any]] = {}
    for mode in SCORING_MODES:
        group = [entry[mode] for entry in report.values()]
        averages[mode] = {key: mean([item[key] for item in group]) for key in ("ndcg10", "precision5", "precision10")}
        for alert_mode in ("threshold", "matched_volume"):
            total = {key: sum(item[alert_mode][key] for item in group) for key in ("volume", "irrelevant", "relevant")}
            rate = total["irrelevant"] / total["volume"] if total["volume"] else None
            averages[mode][alert_mode] = {**total, "irrelevant_rate": rate}
    baseline_average, variant_average = (averages[mode] for mode in SCORING_MODES)
    baseline_ndcg, variant_ndcg = baseline_average["ndcg10"], variant_average["ndcg10"]
    delta = None if baseline_ndcg is None or variant_ndcg is None else variant_ndcg - baseline_ndcg
    baseline_rate = baseline_average["threshold"]["irrelevant_rate"]
    variant_rate = variant_average["threshold"]["irrelevant_rate"]
    sufficient = all(
        item["baseline"]["eligible"] >= 10 and item["baseline"]["relevant_available"] for item in report.values()
    )
    gates = None if not sufficient or baseline_rate is None or variant_rate is None else dict(
        ndcg10=delta is not None and delta >= 0.03 - 1e-12,
        precision5=variant_average["precision5"] >= baseline_average["precision5"],
        irrelevant_rate=variant_rate <= baseline_rate,
        relevant_at_matched_volume=variant_average["matched_volume"]["relevant"] >=
        baseline_average["matched_volume"]["relevant"],
    )
    return dict(commit=COMMIT, split=split, threshold=threshold, postings=len(pool), per_profile=report,
                overall=averages, ndcg10_delta=delta, gates=gates)


def decision(report: dict[str, Any]) -> str:
    gates = report["gates"]
    if gates is None:
        return "insufficient_data"
    return "meets_gates" if all(gates.values()) else "does_not_meet_gates"


def diagnostics(profiles: Profiles, jobs: Jobs, labels: Labels, split: str) -> dict[str, Any]:
    primary = evaluate(None, profiles, jobs, labels, split, production_order=True, include_ties=True)
    alternate = evaluate(None, profiles, jobs, labels, split, include_ties=True)
    company_counts = Counter(
        normalize(job["company_group"]) for job_id, job in jobs.items()
        if job["split"] == split and any(labels.get((profile_id, job_id)) is not None for profile_id in profiles)
    )
    removed_group = min(company_counts, key=lambda group: (-company_counts[group], group)) if company_counts else None
    reduced_jobs = {
        job_id: job for job_id, job in jobs.items()
        if job["split"] == split and normalize(job["company_group"]) != removed_group
    }
    reduced = (
        evaluate(None, profiles, reduced_jobs, labels, split, production_order=True, include_ties=True)
        if removed_group is not None and reduced_jobs else None
    )
    decisions = dict(
        production_order=decision(primary),
        job_id_order=decision(alternate),
        without_largest_company=decision(reduced) if reduced is not None else "insufficient_data",
    )
    return dict(
        production_order=primary,
        job_id_order=alternate,
        company_sensitivity=dict(
            removed_group=removed_group, eligible_postings=company_counts.get(removed_group, 0) if removed_group else 0,
            report=reduced,
        ),
        decisions=decisions,
        inconclusive="insufficient_data" in decisions.values() or len(set(decisions.values())) != 1,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profiles", type=Path, default=HERE / "profiles.json")
    parser.add_argument("--jobs", type=Path, required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--split", choices=SPLITS, required=True)
    parser.add_argument("--diagnostics", action="store_true", help="Compare tie-breakers and company concentration")
    args = parser.parse_args()
    try:
        profiles, jobs, labels = inputs(args.profiles, args.jobs, args.labels)
        report = (
            diagnostics(profiles, jobs, labels, args.split) if args.diagnostics
            else evaluate(None, profiles, jobs, labels, args.split)
        )
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
