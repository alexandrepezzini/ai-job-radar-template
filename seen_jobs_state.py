"""Shared retention rules for the monitor and its snapshot merge."""

from datetime import UTC, datetime, timedelta


LEGACY_OFFSET = "_tg_offset"
SOURCE_HEALTH = "source_health"
SEEN_JOBS_RETENTION = timedelta(days=90)


def validate_source_health(value: object) -> None:
    if not isinstance(value, dict):
        raise ValueError("Invalid source health")
    for label, metrics in value.items():
        if (
            not isinstance(label, str) or not label or not isinstance(metrics, dict)
            or metrics.keys() != {"jobs", "errors", "zero_runs", "warned"}
            or any(type(metrics[key]) is not int or metrics[key] < 0 for key in ("jobs", "errors", "zero_runs"))
            or type(metrics["warned"]) is not bool
        ):
            raise ValueError("Invalid source health entry")


def parse_seen_timestamp(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("Invalid seen-job timestamp")
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError("Seen-job timestamp lacks a timezone")
    return parsed


def retain_seen_jobs(seen: dict, now: datetime) -> dict:
    """Start the retention window for legacy records, without refreshing known ones."""
    now = now.astimezone(UTC)
    cutoff = now - SEEN_JOBS_RETENTION
    migrated = now.isoformat()
    result = {}
    for key, entry in seen.items():
        if key == LEGACY_OFFSET:
            result[key] = entry
        elif key == SOURCE_HEALTH:
            validate_source_health(entry)
            result[key] = entry
        elif not isinstance(entry, dict):
            raise ValueError("Invalid seen-job entry")
        elif "first_seen" not in entry:
            result[key] = {**entry, "first_seen": migrated}
        elif parse_seen_timestamp(entry["first_seen"]) >= cutoff:
            result[key] = entry
    return result
