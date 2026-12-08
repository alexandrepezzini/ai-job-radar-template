"""Merge two job-monitor snapshots without replacing either on validation failure."""

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path


LEGACY_OFFSET = "_tg_offset"
JOB_HASH = re.compile(r"[0-9a-f]{64}")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate object key")
        result[key] = value
    return result


def reject_constant(_value):
    raise ValueError("non-JSON constant")


def read_json(path):
    with path.open(encoding="utf-8") as source:
        data = json.load(source, object_pairs_hook=unique_object, parse_constant=reject_constant)
    # Reject numeric overflow and malformed Unicode escapes as well.
    json.dumps(data, allow_nan=False, ensure_ascii=False).encode("utf-8")
    return data


def timestamp(entry):
    value = entry.get("ts")
    if not isinstance(value, str):
        raise ValueError("invalid seen-job timestamp")
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError("seen-job timestamp lacks a timezone")
    return parsed


def read_seen(path):
    data = read_json(path)
    if not isinstance(data, dict):
        raise ValueError("seen-job state must be an object")
    for key, entry in data.items():
        if key == LEGACY_OFFSET:
            if type(entry) is not int or entry < 0:
                raise ValueError("invalid legacy Telegram offset")
        elif (
            not JOB_HASH.fullmatch(key)
            or not isinstance(entry, dict)
            or not isinstance(entry.get("company"), str)
            or not isinstance(entry.get("title"), str)
        ):
            raise ValueError("invalid seen-job entry")
        else:
            timestamp(entry)
    return data


def merge_seen(local, remote):
    result = remote.copy()
    for key, entry in local.items():
        if key not in result:
            result[key] = entry
        elif key == LEGACY_OFFSET:
            result[key] = max(entry, result[key])
        elif timestamp(entry) > timestamp(result[key]):
            result[key] = entry
    return result


def merge_files(local, destination):
    remote = read_seen(destination)
    merged = merge_seen(read_seen(local), remote)
    if merged == remote:
        return
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent, delete=False) as temp:
            temp_path = Path(temp.name)
            json.dump(merged, temp, indent=2, ensure_ascii=False, allow_nan=False, sort_keys=True)
            temp.write("\n")
        read_seen(temp_path)
        os.replace(temp_path, destination)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--validate-json", type=Path)
    modes.add_argument("--validate-seen", type=Path)
    parser.add_argument("files", nargs="*", type=Path)
    args = parser.parse_args()
    try:
        if args.validate_json is not None and not args.files:
            read_json(args.validate_json)
        elif args.validate_seen is not None and not args.files:
            read_seen(args.validate_seen)
        elif len(args.files) == 2 and args.validate_json is None and args.validate_seen is None:
            merge_files(*args.files)
        else:
            parser.error("provide two snapshots, or one validation input")
    except (OSError, ValueError, RecursionError, OverflowError):
        # Never include parser excerpts, filenames, or state values in CI logs.
        print("Could not validate or merge state JSON.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
