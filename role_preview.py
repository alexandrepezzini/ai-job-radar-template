"""Read-only role discovery worker for `python -m role_preview`.

The subprocess boundary isolates the legacy monitor's module-level settings. Public
feed requests never include profile data; filtering only uses the supplied settings.
"""

import json
import logging
import sys
from collections.abc import Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from threading import Lock
from typing import Literal, TypedDict

MAX_SUGGESTIONS = 20
_MAX_INPUT_CHARS = 65_536
_PROFILE_LOCK = Lock()
logger = logging.getLogger(__name__)


class Suggestion(TypedDict):
    title: str
    company: str
    location: str
    skills: list[str]
    gaps: list[str]


class SourceSummary(TypedDict):
    name: str
    jobs: int
    status: Literal["complete", "partial", "unavailable"]


class PreviewResult(TypedDict):
    suggestions: list[Suggestion]
    sources: list[SourceSummary]


class InvalidProfile(ValueError):
    """The stdin payload was not a supported preview profile."""


def _profile_settings(profile: object) -> tuple[dict[str, object], str | None]:
    import config as cfg
    from core_setup import parse_utc_offset

    if not isinstance(profile, dict):
        raise InvalidProfile("Expected a JSON profile object")
    fields = {
        "experience_years", "target_titles", "target_region", "career_preset", "senior_only",
        "max_job_age_days", "utc_offset", "start_hour", "end_hour", "min_salary_brl", "min_salary_usd",
    }
    if profile.keys() - fields:
        raise InvalidProfile("Unexpected preview profile fields")

    def integer(key: str, default: int, low: int, high: int | None = None) -> int:
        value = profile.get(key, default)
        if type(value) is not int or value < low or (high is not None and value > high):
            raise InvalidProfile(f"Invalid {key}")
        return value

    experience = profile.get("experience_years", {})
    if not isinstance(experience, dict) or any(
        not isinstance(skill, str) or not skill.strip() or type(years) is not int or years < 0
        for skill, years in experience.items()
    ):
        raise InvalidProfile("Invalid experience_years")
    titles = profile.get("target_titles", [])
    if not isinstance(titles, list) or not all(isinstance(title, str) for title in titles):
        raise InvalidProfile("Invalid target_titles")
    region = profile.get("target_region")
    if region is not None and not isinstance(region, str):
        raise InvalidProfile("Invalid target_region")
    region = (region.strip() or None) if region else None
    preset_name = profile.get("career_preset", "general_remote")
    if not isinstance(preset_name, str) or preset_name not in cfg.CAREER_PRESETS:
        raise InvalidProfile("Invalid career_preset")
    preset = cfg.CAREER_PRESETS[preset_name]
    senior_only = profile.get("senior_only", True)
    if type(senior_only) is not bool:
        raise InvalidProfile("Invalid senior_only")
    _, brl, usd, age, default_offset, start, end = cfg._DEFAULT_PROFILE_LIMITS
    offset = profile.get("utc_offset", default_offset)
    if type(offset) not in (str, int, float):
        raise InvalidProfile("Invalid utc_offset")
    try:
        utc_offset = parse_utc_offset(offset)
    except ValueError:
        raise InvalidProfile("Invalid utc_offset") from None
    excluded = [*preset["exclude_titles"]]
    if senior_only:
        excluded.extend(cfg._SENIOR_ONLY_EXCLUSIONS)
    return {
        "USER_EXPERIENCE_YEARS": experience,
        "TITLE_KEYWORDS": [normalized for title in titles if (normalized := " ".join(title.split()).lower())],
        "EXCLUDE_TITLE_KEYWORDS": excluded,
        "TECH_ANCHORS": preset["tech_anchors"],
        "ALLOWED_REMOTE_LOCATIONS": cfg._DEFAULT_REMOTE_LOCATIONS,
        "MAX_JOB_AGE_DAYS": integer("max_job_age_days", age, 1, 90),
        "LOCAL_UTC_OFFSET": utc_offset,
        "ALLOWED_START_HOUR": integer("start_hour", start, 0, 23),
        "ALLOWED_END_HOUR": integer("end_hour", end, 0, 23),
        "MIN_SALARY_BRL": integer("min_salary_brl", brl, 0),
        "MIN_SALARY_USD": integer("min_salary_usd", usd, 0),
    }, region


@contextmanager
def _runtime_settings(settings: Mapping[str, object]) -> Iterator[None]:
    # The shared filters use config globals. Do not call load_runtime_profile(),
    # which reads the saved profile, résumé, and ATS registry from disk.
    import config as cfg

    with _PROFILE_LOCK:
        previous = {key: getattr(cfg, key) for key in settings}
        try:
            for key, value in settings.items():
                setattr(cfg, key, value)
            yield
        finally:
            for key, value in previous.items():
                setattr(cfg, key, value)


def collect_public_jobs() -> tuple[list[dict], list[SourceSummary]]:
    """Run each allowlisted public connector once with its existing limits."""
    import job_monitor as monitor

    connectors = (
        ("Himalayas (USD)", monitor.fetch_himalayas),
        ("Jobicy LATAM", monitor.fetch_jobicy),
        ("Remotive (USD)", monitor.fetch_remotive),
        ("WeWorkRemotely", monitor.fetch_weworkremotely),
    )
    jobs: list[dict] = []
    sources: list[SourceSummary] = []
    with ThreadPoolExecutor(max_workers=len(connectors)) as pool:
        tasks = [(name, pool.submit(fetch)) for name, fetch in connectors]
        # Consume in declaration order, so timing does not change equal-rank suggestions.
        for name, task in tasks:
            status: Literal["complete", "partial", "unavailable"] = "complete"
            rows: list[dict] = []
            try:
                fetched = task.result()
                if not isinstance(fetched, list):
                    raise TypeError("Unexpected source result")
                rows = [row for row in fetched if isinstance(row, dict)]
                errors = len(fetched) - len(rows)
                available = bool(rows)
                if isinstance(fetched, monitor.SourceJobs):
                    errors += fetched.errors
                    available = available or bool(fetched.valid_listings)
                    stops = set(fetched.pagination_stops) | {fetched.pagination_stop}
                    if monitor._INCOMPLETE_STOPS.intersection(stops):
                        status = "partial"
                if errors and status == "complete":
                    status = "partial" if available else "unavailable"
            except Exception as exc:
                logger.warning("[SOURCE] %s failed (%s)", name, type(exc).__name__)
                status = "unavailable"
            sources.append({"name": name, "jobs": len(rows), "status": status})
            jobs.extend(rows)
    return jobs, sources


def _suggest_roles(jobs: list[dict], region: str | None, now: datetime) -> list[Suggestion]:
    import config as cfg
    import job_monitor as monitor
    import weekly_audit as audit

    skills = audit._profile_skill_patterns()
    minimum = audit._SKILL_CANDIDATE_MIN_MATCHES
    if len(skills) < minimum:
        return []
    current_titles = {title.casefold() for title in cfg.TITLE_KEYWORDS}
    best: dict[str, audit.SkillCandidate] = {}
    for job in jobs:
        title = " ".join(monitor._source_text(job.get("title")).split())
        company, url = (monitor._source_text(job.get(key)).strip() for key in ("company", "url"))
        if not title or not company or not url:
            continue
        key = title.casefold()
        if key in current_titles or cfg.title_rejection_reason(title) != "Outside target role scope":
            continue
        published = job.get("published_dt")
        if published is not None and not isinstance(published, datetime):
            continue
        if not monitor.is_within_max_age(published, now=now):
            continue
        location, description = (monitor._source_text(job.get(key)) for key in ("location", "description"))
        passes, _ = monitor.passes_mandatory_filters(
            title, location, description, target_region=region, now=now, skip_role_scope=True,
        )
        if not passes:
            continue
        evidence = monitor.clean_description(description[:audit._DESCRIPTION_ROLE_MAX_CHARS])
        matched, gaps, required_matches = audit._skill_evidence(evidence, skills)
        if len(matched) >= minimum:
            candidate = audit.SkillCandidate(company, title, location, url, matched, gaps, required_matches)
            if key not in best or candidate.rank() < best[key].rank():
                best[key] = candidate
    return [
        {"title": row.title, "company": row.company, "location": row.location,
         "skills": list(row.matched), "gaps": list(row.duration_gaps)}
        for row in sorted(best.values(), key=audit.SkillCandidate.rank)[:MAX_SUGGESTIONS]
    ]


def preview_roles(profile: object, *, now: datetime | None = None) -> PreviewResult:
    """Collect public jobs and rank adjacent titles using only the supplied profile."""
    settings, region = _profile_settings(profile)
    jobs, sources = collect_public_jobs()
    with _runtime_settings(settings):
        suggestions = _suggest_roles(jobs, region, now if now is not None else datetime.now(UTC))
    return {"suggestions": suggestions, "sources": sources}


def main() -> int:
    try:
        input_text = sys.stdin.read(_MAX_INPUT_CHARS + 1)
        if len(input_text) > _MAX_INPUT_CHARS:
            raise InvalidProfile("Preview profile exceeds the input limit")
        try:
            profile = json.loads(input_text)
        except (ValueError, RecursionError):
            raise InvalidProfile("Invalid preview input") from None
        result = preview_roles(profile)
    except InvalidProfile as exc:
        # Never echo stdin: a caller may accidentally supply sensitive content.
        print(exc, file=sys.stderr)
        return 2
    print(json.dumps(result, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
