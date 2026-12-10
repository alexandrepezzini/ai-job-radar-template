"""Opt-in paired replay of public SmartRecruiters posting details against a local snapshot."""

import argparse
import json
import re
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Literal, TypedDict
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

import config as cfg
import job_monitor as monitor
from outbound_https import OutboundPolicyError, https_target
from replay_titles import read_snapshot

_MAX_ATTEMPTS = 15
_BUDGET_SECONDS = 60.0
_STOP_STATUSES = frozenset({401, 403, 422, 429, 999})
_CARD_HOST = "jobs.smartrecruiters.com"
_CARD_PATH = re.compile(r"/([A-Za-z0-9][A-Za-z0-9_-]{0,62})/([A-Za-z0-9][A-Za-z0-9_-]{0,127})/?")
_ADJACENT = re.compile(r"\b(?:engineer(?:ing)?|developer|devops|sre|cloud|security|platform|support|technical)\b", re.I)
_ONSITE = re.compile(r"\b(?:hybrid|híbrido|hibrido|on[ -]?site|presencial)\b", re.I)
_COUNTRIES = {"br": "Brazil", "us": "United States", "gb": "United Kingdom", "mx": "Mexico", "ca": "Canada"}

type Cohort = Literal["target_title", "adjacent_title"]


class Assessment(TypedDict):
    mandatory: bool
    fit_percent: float | None


class Comparison(TypedDict):
    url: str
    cohort: Cohort
    before: Assessment
    after: Assessment
    description_chars: int
    location_updated: bool
    passes_other_filters_after: bool


class Report(TypedDict):
    stop: str
    attempts_by_cohort: dict[str, int]
    failures: dict[str, int]
    postings: list[Comparison]
    usable_descriptions: int
    locations_updated: int
    newly_passed_mandatory: int
    newly_met_threshold: int
    threshold: int
    elapsed_seconds: float


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _object(value: object) -> Mapping[str, object]:
    return value if isinstance(value, dict) else {}


def _card_ref(job: Mapping[str, object]) -> tuple[str, str] | None:
    try:
        canonical, _, _ = https_target(_text(job.get("url")), lambda host: host == _CARD_HOST)
    except OutboundPolicyError:
        return None
    match = _CARD_PATH.fullmatch(urlsplit(canonical).path)
    if match is None or match[1].lower() not in {board.lower() for board in cfg.SMARTRECRUITERS_COMPANIES}:
        return None
    return match[1].lower(), match[2]


def _cohort(job: Mapping[str, object], now: datetime, region: str | None) -> Cohort | None:
    title, location = _text(job.get("title")), _text(job.get("location"))
    if job.get("source") != "SmartRecruiters" or not title or _ONSITE.search(location):
        return None
    published = job.get("published_dt")
    if published is not None and (
        not isinstance(published, datetime) or not monitor.is_within_max_age(published, now=now)
    ):
        return None
    restricted = {match["region"] for match in monitor._REGION_ONLY.finditer(monitor._normalized_text(location))}
    if restricted and not restricted.intersection(monitor._region_names(region)):
        return None
    rejection = cfg.title_rejection_reason(title)
    if rejection is None:
        return "target_title"
    if rejection == "Outside target role scope" and _ADJACENT.search(title):
        return "adjacent_title"
    return None


def _visible_text(value: object) -> str:
    return monitor._parsed_description(BeautifulSoup(_text(value), "html.parser"))


def _detail(payload: object, location: str) -> tuple[str, str]:
    data = _object(payload)
    sections = _object(_object(data.get("jobAd")).get("sections"))
    body = _visible_text(_object(sections.get("jobDescription")).get("text"))
    qualifications = _visible_text(_object(sections.get("qualifications")).get("text"))
    description = "\n\n".join(filter(None, (body, f"Qualifications\n{qualifications}" if qualifications else "")))
    geo = _object(data.get("location"))
    country = _text(geo.get("country"))
    country = _COUNTRIES.get(country.lower(), country)
    places = " ".join(filter(None, (_text(geo.get("city")), _text(geo.get("region")), country)))
    if geo.get("remote") is True and places and country:
        location = f"Remote - {places}"
    elif geo.get("remote") is False:
        location = f"On-site - {places or location}"
    return description, location


def _assess(title: str, location: str, description: str, region: str | None, resume: str, now: datetime) -> Assessment:
    mandatory, _ = monitor.passes_mandatory_filters(title, location, description, target_region=region, now=now)
    fit = monitor.evaluate_job_fit(title, description, resume_text=resume) if mandatory else None
    return {"mandatory": mandatory, "fit_percent": float(fit["fit_percent"]) if fit is not None else None}


def run_pilot(jobs: Sequence[Mapping[str, object]], *, now: datetime, region: str | None, resume: str) -> Report:
    cohorts: dict[Cohort, list[tuple[tuple[str, str], Mapping[str, object]]]] = {
        "target_title": [], "adjacent_title": [],
    }
    identities: set[tuple[str, str]] = set()
    for job in jobs:
        candidate_cohort = _cohort(job, now, region)
        ref = _card_ref(job) if candidate_cohort is not None else None
        if candidate_cohort is not None and ref is not None and ref not in identities:
            identities.add(ref)
            cohorts[candidate_cohort].append((ref, job))
    adjacent = cohorts["adjacent_title"][:5]
    target = cohorts["target_title"][:_MAX_ATTEMPTS - len(adjacent)]
    attempts: Counter[str] = Counter()
    failures: Counter[str] = Counter()
    comparisons: list[Comparison] = []
    stop = "sample_complete"
    started = time.monotonic()
    batches: tuple[tuple[Cohort, list[tuple[tuple[str, str], Mapping[str, object]]]], ...] = (
        ("target_title", target), ("adjacent_title", adjacent),
    )
    for cohort, sample in batches:
        for (board, posting_id), job in sample:
            remaining = _BUDGET_SECONDS - (time.monotonic() - started)
            if remaining <= 1:
                stop = "time_budget"
                break
            base = f"https://{monitor.ATS_API_HOSTS['smartrecruiters']}/v1/companies"
            response = monitor.safe_get(
                f"{base}/{board}/postings/{posting_id}", ats="smartrecruiters", timeout=min(8.0, remaining - 0.65),
                max_retries=1, allow_redirects=False, return_rate_limit_response=True,
            )
            attempts[cohort] += 1
            if response is None or response.status_code != 200:
                status = response.status_code if response is not None else None
                failure = f"http_{status}" if status is not None else "transport"
                failures[failure] += 1
                if status in _STOP_STATUSES:
                    stop = failure
                    break
                continue
            title, location = _text(job.get("title")), _text(job.get("location"))
            try:
                description, new_location = _detail(response.json(), location)
            except (ValueError, RecursionError):
                failures["invalid_payload"] += 1
                continue
            if not description:
                failures["missing_description"] += 1
                continue
            comparisons.append({
                "url": f"https://{_CARD_HOST}/{board}/{posting_id}", "cohort": cohort,
                "before": _assess(title, location, _text(job.get("description")), region, resume, now),
                "after": _assess(title, new_location, description, region, resume, now),
                "description_chars": len(description), "location_updated": location != new_location,
                "passes_other_filters_after": monitor.passes_mandatory_filters(
                    title, new_location, description, target_region=region, now=now, skip_role_scope=True,
                )[0],
            })
        if stop != "sample_complete":
            break
    threshold = cfg.MIN_FIT_PERCENT
    return {
        "stop": stop, "attempts_by_cohort": dict(attempts), "failures": dict(failures), "postings": comparisons,
        "usable_descriptions": sum(row["description_chars"] >= 250 for row in comparisons),
        "locations_updated": sum(row["location_updated"] for row in comparisons),
        "newly_passed_mandatory": sum(
            row["after"]["mandatory"] and not row["before"]["mandatory"] for row in comparisons
        ),
        "newly_met_threshold": sum(
            (after := row["after"]["fit_percent"]) is not None and after >= threshold
            and ((before := row["before"]["fit_percent"]) is None or before < threshold)
            for row in comparisons
        ),
        "threshold": threshold, "elapsed_seconds": round(time.monotonic() - started, 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enrich", required=True, action="store_true", help="Opt in to public detail requests.")
    parser.add_argument("--snapshot", required=True, type=Path)
    parser.add_argument("--profile", required=True, type=Path)
    args = parser.parse_args()
    try:
        if not args.profile.is_file():
            raise ValueError("Profile missing.")
        now, jobs = read_snapshot(args.snapshot)
        profile = cfg.load_runtime_profile(str(args.profile))
        region = _text(profile.get("target_region")) or None
    except (OSError, ValueError, TypeError, AttributeError):
        parser.error("Could not load the local profile or snapshot.")
    print(json.dumps(run_pilot(jobs, now=now, region=region, resume=cfg.RESUME_PROFILE_TEXT), indent=2))


if __name__ == "__main__":
    main()
