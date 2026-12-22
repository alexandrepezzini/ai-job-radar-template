"""Private dashboard snapshots. Never serialize whole postings or profile input."""

import argparse
import json
import os
import re
import stat
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal, NotRequired, TypedDict, overload
from urllib.parse import unquote

from glassdoor_registry import resolve_glassdoor_url, safe_glassdoor_url
from outbound_https import OutboundPolicyError, https_target

MATCHES_PATH = Path("data/latest_matches.json")
AUDIT_PATH = Path("data/latest_audit.json")
MAX_MATCHES = 100
_MAX_SNAPSHOT_BYTES = 2_000_000
MatchKind = Literal["matches", "audit"]
SourceStatus = Literal["complete", "partial", "unavailable"]
DetailMode = Literal["description", "title_location_only"]


class Match(TypedDict):
    id: str
    title: str
    company: str
    location: str
    source: str
    url: str
    fit_percent: float
    salary_info: str | None
    matched_at: str
    description_excerpt: NotRequired[str]
    matched_skills: NotRequired[list[str]]
    missing_skills: NotRequired[list[str]]
    glassdoor_url: NotRequired[str | None]
    connection_names: NotRequired[list[str]]
    connection_count: NotRequired[int]


class SourceRow(TypedDict):
    source: str
    status: SourceStatus
    detail_mode: DetailMode
    fetched_count: int
    matched_count: int


class SkillRow(TypedDict, total=False):
    skill: str
    title: str
    company: str
    url: str


class ScanFunnel(TypedDict):
    fetched: int
    unique: int
    passed_age: int
    passed_mandatory: int
    met_threshold: int


class DiagnosticRow(TypedDict):
    label: str
    count: int


class ScanDiagnostics(TypedDict):
    funnel: ScanFunnel
    top_rejections: list[DiagnosticRow]
    top_demanded_skills: list[DiagnosticRow]
    top_skill_gaps: list[DiagnosticRow]


REJECTION_LABELS = {
    "role_scope", "excluded_title", "technical_anchors", "blocked_location", "visa",
    "hybrid", "remote_indicator", "remote_region", "availability", "other",
}


def is_diagnostic_skill(value: object) -> bool:
    return (
        isinstance(value, str) and 0 < len(value) <= 80 and value == value.strip()
        and any(char.isalnum() for char in value)
        and all(char.isalnum() or char in " +#.-" for char in value)
    )


class MatchesSnapshot(TypedDict):
    schema_version: Literal[1]
    generated_at: str
    matches: list[Match]
    diagnostics: NotRequired[ScanDiagnostics]


class DiscoverySummary(TypedDict):
    ats: list[str]
    json_ld: list[str]
    paused: list[str]


class AuditSnapshot(TypedDict):
    schema_version: Literal[1]
    generated_at: str
    source_health: list[SourceRow]
    skill_candidates: list[SkillRow]
    discovery: NotRequired[DiscoverySummary]


def export_enabled(local_opt_in: bool) -> bool:
    # Actions callers must first pass enforce_private_actions_guard().
    return os.environ.get("GITHUB_ACTIONS") == "true" or local_opt_in


def safe_posting_url(value: object) -> str | None:
    """Validate browser links without network access; omit query strings and fragments."""
    if not isinstance(value, str) or len(value) > 2048:
        return None
    try:
        canonical, host, target = https_target(value)
    except OutboundPolicyError:
        return None
    if host.endswith((".localhost", ".local", ".internal", ".home.arpa")):
        return None
    path = unquote(target.split("?", 1)[0])
    if path.startswith("//") or "\\" in path or any(ord(char) < 32 or ord(char) == 127 for char in path):
        return None
    return canonical.split("?", 1)[0]


def _text(value: object, limit: int = 256) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:limit].strip()


def clean_connection_name(value: object) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = "".join(character for character in value if character.isprintable() or character.isspace())
    return _text(cleaned, 96)


def clean_connection_names(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(name for entry in value[:10] if (name := clean_connection_name(entry))))


def utc_timestamp(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 40 or "T" not in value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return _utc(parsed) if parsed.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def _utc(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("An offset-aware snapshot timestamp is required")
    return value.astimezone(UTC).isoformat(timespec="microseconds").removesuffix("+00:00").removesuffix(".000000") + "Z"


_JOB_EXCERPT_TERMS = (
    "Active Directory", "Ansible", "AWS", "Azure", "Bash", "C#", "C++", "CI/CD", "CSS", "Docker",
    "Git", "GitHub Actions", "Go", "Google Cloud", "HTML", "ITIL", "Java", "JavaScript", "Jira",
    "Kubernetes", "Linux", "MySQL", "Node.js", "PostgreSQL", "PowerShell", "Python", "React",
    "Redis", "Ruby", "Rust", "Salesforce", "Scrum", "ServiceNow", "SQL", "SQL Server",
    "Terraform", "TypeScript", "Windows Server", "Zendesk",
)
_JOB_EXCERPT_LABELS = {term.casefold(): term for term in _JOB_EXCERPT_TERMS}
_JOB_EXCERPT_RE = re.compile(
    r"(?<![\w+#])(?:" + "|".join(map(re.escape, sorted(_JOB_EXCERPT_TERMS, key=len, reverse=True))) +
    r")(?![\w+#])", re.IGNORECASE | re.ASCII,
)


def job_description_excerpt(value: object) -> str:
    """Keep only fixed vocabulary from a posting, in order of first appearance."""
    if not isinstance(value, str):
        return ""
    matches = dict.fromkeys(
        _JOB_EXCERPT_LABELS[match.group().casefold()]
        for match in _JOB_EXCERPT_RE.finditer(value[:60_000])
    )
    return ", ".join(list(matches)[:30])


def clean_skill_labels(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for entry in value[:20]:
        if not isinstance(entry, str):
            continue
        cleaned = entry.strip()
        if not is_diagnostic_skill(cleaned):
            continue
        key = cleaned.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(cleaned)
        if len(result) >= 10:
            break
    return result


def _match(raw: Mapping[str, object], when: str) -> Match | None:
    key, score = raw.get("id"), raw.get("fit_percent")
    url = safe_posting_url(raw.get("url"))
    title, company, source = (_text(raw.get(field)) for field in ("title", "company", "source"))
    if (
        not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key)
        or isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 100
        or not url or not title or not company or not source
    ):
        return None
    result: Match = {
        "id": key, "title": title, "company": company, "location": _text(raw.get("location")),
        "source": source, "url": url, "fit_percent": score, "salary_info": _text(raw.get("salary_info"), 128) or None,
        "matched_at": utc_timestamp(raw.get("matched_at")) or when,
    }
    excerpt = job_description_excerpt(raw.get("description_excerpt"))
    if excerpt:
        result["description_excerpt"] = excerpt
    matched_skills = clean_skill_labels(raw.get("matched_skills"))
    if matched_skills:
        result["matched_skills"] = matched_skills
    missing_skills = clean_skill_labels(raw.get("missing_skills"))
    if missing_skills:
        result["missing_skills"] = missing_skills
    names = clean_connection_names(raw.get("connection_names"))
    count = raw.get("connection_count")
    if names and isinstance(count, int) and not isinstance(count, bool) and len(names) <= count <= 2**53 - 1:
        result["connection_names"] = names
        result["connection_count"] = count
    # Never trust a review URL supplied by a source or a historical snapshot.
    if (reviews := safe_glassdoor_url(resolve_glassdoor_url(company))) is not None:
        result["glassdoor_url"] = reviews
    return result


def skill_row(skill: str, title: str, company: str, raw_url: str) -> SkillRow | None:
    skill, title, company = _text(skill, 80), _text(title), _text(company)
    if not skill or not title or not company:
        return None
    result: SkillRow = {"skill": skill, "title": title, "company": company}
    if (url := safe_posting_url(raw_url)) is not None:
        result["url"] = url
    return result


def _json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate snapshot key")
        result[key] = value
    return result


def _regular_status(path: Path) -> bool:
    """Reject symlinks, special files, and non-directory parents, even if dangling."""
    parent = path.parent
    if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
        raise ValueError("Unsafe snapshot directory")
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(mode) or mode & 0o111:
        raise ValueError("Unsafe snapshot file")
    return True


def _objects(value: object, maximum: int) -> list[dict[str, object]]:
    if not isinstance(value, list) or len(value) > maximum or any(not isinstance(item, dict) for item in value):
        raise ValueError("Invalid snapshot rows")
    return value


def _source_row(raw: Mapping[str, object]) -> SourceRow:
    status, mode = raw.get("status"), raw.get("detail_mode")
    fetched, matched = raw.get("fetched_count"), raw.get("matched_count")
    source = _text(raw.get("source"))
    if (
        not source or status not in ("complete", "partial", "unavailable")
        or mode not in ("description", "title_location_only")
        or type(fetched) is not int or type(matched) is not int or not 0 <= matched <= fetched
    ):
        raise ValueError("Invalid snapshot source health")
    # Construct literal values only after validation.
    return {"source": source, "status": "complete" if status == "complete" else (
        "partial" if status == "partial" else "unavailable"
    ), "detail_mode": "description" if mode == "description" else "title_location_only",
        "fetched_count": fetched, "matched_count": matched}


def _company_rows(value: object, limit: int) -> list[str]:
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError("Invalid discovery summary")
    names: list[str] = []
    for entry in value:
        name = _text(entry, 128)
        if not name or name != entry:
            raise ValueError("Invalid discovery company")
        names.append(name)
    return names


def _discovery_summary(value: object) -> DiscoverySummary:
    if not isinstance(value, dict) or set(value) != {"ats", "json_ld", "paused"}:
        raise ValueError("Invalid discovery summary")
    ats, direct = _company_rows(value["ats"], 8), _company_rows(value["json_ld"], 8)
    if len(ats) + len(direct) > 8:
        raise ValueError("Discovery summary exceeds weekly promotion budget")
    return DiscoverySummary(ats=ats, json_ld=direct, paused=_company_rows(value["paused"], 150))


def _diagnostic_count(value: object) -> int:
    if type(value) is not int or not 0 <= value <= 2**53 - 1:
        raise ValueError("Invalid diagnostic count")
    return value


def _diagnostic_rows(value: object, *, rejections: bool = False) -> list[DiagnosticRow]:
    result: list[DiagnosticRow] = []
    labels: set[str] = set()
    for row in _objects(value, 5):
        label = row.get("label")
        if set(row) != {"label", "count"} or not isinstance(label, str) or label in labels:
            raise ValueError("Invalid diagnostic row")
        if not (label in REJECTION_LABELS if rejections else is_diagnostic_skill(label)):
            raise ValueError("Invalid diagnostic label")
        labels.add(label)
        result.append({"label": label, "count": _diagnostic_count(row["count"])})
    return result


def _scan_diagnostics(data: object) -> ScanDiagnostics:
    if not isinstance(data, dict) or set(data) != {
        "funnel", "top_rejections", "top_demanded_skills", "top_skill_gaps",
    }:
        raise ValueError("Invalid scan diagnostics")
    raw = data["funnel"]
    if not isinstance(raw, dict) or set(raw) != set(ScanFunnel.__required_keys__):
        raise ValueError("Invalid scan funnel")
    funnel: ScanFunnel = {
        "fetched": _diagnostic_count(raw["fetched"]),
        "unique": _diagnostic_count(raw["unique"]),
        "passed_age": _diagnostic_count(raw["passed_age"]),
        "passed_mandatory": _diagnostic_count(raw["passed_mandatory"]),
        "met_threshold": _diagnostic_count(raw["met_threshold"]),
    }
    if not (funnel["fetched"] >= funnel["unique"] >= funnel["passed_age"]
            >= funnel["passed_mandatory"] >= funnel["met_threshold"]):
        raise ValueError("Invalid scan funnel order")
    return {
        "funnel": funnel,
        "top_rejections": _diagnostic_rows(data["top_rejections"], rejections=True),
        "top_demanded_skills": _diagnostic_rows(data["top_demanded_skills"]),
        "top_skill_gaps": _diagnostic_rows(data["top_skill_gaps"]),
    }


@overload
def read_snapshot(path: Path, kind: Literal["matches"]) -> MatchesSnapshot: ...


@overload
def read_snapshot(path: Path, kind: Literal["audit"]) -> AuditSnapshot: ...


def read_snapshot(path: Path, kind: MatchKind) -> MatchesSnapshot | AuditSnapshot:
    if not _regular_status(path):
        raise FileNotFoundError("Snapshot is missing")
    with path.open("rb") as handle:
        content = handle.read(_MAX_SNAPSHOT_BYTES + 1)
    if len(content) > _MAX_SNAPSHOT_BYTES:
        raise ValueError("Snapshot exceeds the byte limit")
    data: object = json.loads(content, object_pairs_hook=_json_object)
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ValueError("Unknown snapshot schema")
    when = utc_timestamp(data.get("generated_at"))
    if when is None or when != data.get("generated_at"):
        raise ValueError("Invalid snapshot timestamp")
    match_fields = {"schema_version", "generated_at", "matches"}
    if kind == "matches" and set(data) in (match_fields, match_fields | {"diagnostics"}):
        matches: list[Match] = []
        ids: set[str] = set()
        for row in _objects(data["matches"], MAX_MATCHES):
            match = _match(row, when)
            if match is None or match["id"] in ids:
                raise ValueError("Invalid match row")
            # An audit can add a review link after this row was written.
            expected = dict(match)
            if "glassdoor_url" not in row:
                expected.pop("glassdoor_url", None)
            if row != expected:
                raise ValueError("Invalid match row")
            ids.add(match["id"])
            matches.append(match)
        snapshot: MatchesSnapshot = {"schema_version": 1, "generated_at": when, "matches": matches}
        if "diagnostics" in data:
            snapshot["diagnostics"] = _scan_diagnostics(data["diagnostics"])
        return snapshot
    audit_fields = {"schema_version", "generated_at", "source_health", "skill_candidates"}
    if kind == "audit" and set(data) in (audit_fields, audit_fields | {"discovery"}):
        sources: list[SourceRow] = []
        for row in _objects(data["source_health"], 100):
            source = _source_row(row)
            if row != source:
                raise ValueError("Invalid source row")
            sources.append(source)
        skills: list[SkillRow] = []
        for row in _objects(data["skill_candidates"], 100):
            skill = skill_row(_text(row.get("skill")), _text(row.get("title")), _text(row.get("company")),
                              _text(row.get("url"), 2048))
            if skill is None or skill != row:
                raise ValueError("Invalid skill row")
            skills.append(skill)
        audit: AuditSnapshot = {
            "schema_version": 1, "generated_at": when, "source_health": sources, "skill_candidates": skills,
        }
        if "discovery" in data:
            audit["discovery"] = _discovery_summary(data["discovery"])
        return audit
    raise ValueError("Unexpected snapshot fields")


def _atomic_write(path: Path, snapshot: MatchesSnapshot | AuditSnapshot) -> None:
    _regular_status(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp: Path | None = None
    try:
        with NamedTemporaryFile(dir=path.parent, encoding="utf-8", mode="w", delete=False,
                                prefix=f".{path.name}.", suffix=".tmp") as handle:
            tmp = Path(handle.name)
            json.dump(snapshot, handle, ensure_ascii=False, allow_nan=False, indent=2)
            handle.write("\n")
        tmp.replace(path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def write_matches(
    path: Path, candidates: Iterable[Mapping[str, object]], *, now: datetime,
    connection_details: Callable[[str], tuple[int, list[str]]] | None = None,
    diagnostics: ScanDiagnostics | None = None,
) -> None:
    when = _utc(now)
    prior = read_snapshot(path, "matches")["matches"] if _regular_status(path) else []
    merged = {row["id"]: row for row in prior}
    for item in candidates:
        if (row := _match(item, when)) is not None:
            key = row["id"]
            if key in merged:
                row["matched_at"] = min(row["matched_at"], merged[key]["matched_at"], key=datetime.fromisoformat)
            merged[key] = row
    recent = sorted(
        merged.values(), key=lambda row: (datetime.fromisoformat(row["matched_at"]), row["fit_percent"], row["id"]),
        reverse=True,
    )
    recent = recent[:MAX_MATCHES]
    if connection_details is not None:
        for match in recent:
            names_count, names = connection_details(match["company"])
            match.pop("connection_names", None)
            match.pop("connection_count", None)
            if names:
                match["connection_names"] = names
                match["connection_count"] = names_count
    snapshot: MatchesSnapshot = {"schema_version": 1, "generated_at": when, "matches": recent}
    if diagnostics is not None:
        snapshot["diagnostics"] = _scan_diagnostics(diagnostics)
    _atomic_write(path, snapshot)


def write_audit(
    path: Path, sources: list[SourceRow], skills: list[SkillRow], *, now: datetime,
    discovery: DiscoverySummary | None = None,
) -> None:
    snapshot: AuditSnapshot = {
        "schema_version": 1, "generated_at": _utc(now), "source_health": sources, "skill_candidates": skills,
    }
    if discovery is not None:
        snapshot["discovery"] = _discovery_summary(discovery)
    _atomic_write(path, snapshot)


def _main() -> None:
    parser = argparse.ArgumentParser(description="Validate a private dashboard snapshot")
    parser.add_argument("kind", choices=("matches", "audit"))
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    try:
        if args.kind == "matches":
            read_snapshot(args.path, "matches")
        else:
            read_snapshot(args.path, "audit")
    except (OSError, ValueError, RecursionError):
        parser.exit(1, "Invalid dashboard snapshot.\n")


if __name__ == "__main__":
    _main()
