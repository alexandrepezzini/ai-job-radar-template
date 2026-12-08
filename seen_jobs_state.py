"""Shared retention rules for the monitor and its snapshot merge."""

from datetime import UTC, datetime, timedelta


LEGACY_OFFSET = "_tg_offset"
SEEN_JOBS_RETENTION = timedelta(days=90)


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
        elif not isinstance(entry, dict):
            raise ValueError("Invalid seen-job entry")
        elif "first_seen" not in entry:
            result[key] = {**entry, "first_seen": migrated}
        elif parse_seen_timestamp(entry["first_seen"]) >= cutoff:
            result[key] = entry
    return result
