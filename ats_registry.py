"""Persist verified ATS board slugs separately from application code."""

import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

SUPPORTED_ATS = ("greenhouse", "lever", "ashby")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,62}$")
REGISTRY_PATH = Path("state/ats_registry.json")
MAX_NEW_BOARDS_PER_RUN = 3


def valid_slug(slug: object) -> bool:
    return isinstance(slug, str) and SLUG_RE.fullmatch(slug) is not None


def load_registry() -> dict[str, list[str]]:
    try:
        with REGISTRY_PATH.open(encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        data = {}
    if not isinstance(data, dict):
        raise ValueError("ATS registry must be a JSON object")

    registry: dict[str, list[str]] = {}
    for ats in SUPPORTED_ATS:
        slugs = data.get(ats, [])
        if not isinstance(slugs, list):
            raise ValueError(f"ATS registry bucket {ats} must be a list")
        registry[ats] = list(dict.fromkeys(slug for slug in slugs if valid_slug(slug)))
    return registry


def register_boards(found: dict[str, list[str]]) -> list[str]:
    """Record verified boards in provider order, with a single weekly writer."""
    registry = load_registry()
    added: list[str] = []
    for ats, bucket in registry.items():
        for slug in found.get(ats, []):
            if len(added) >= MAX_NEW_BOARDS_PER_RUN:
                break
            if valid_slug(slug) and slug not in bucket:
                bucket.append(slug)
                added.append(f"{ats}:{slug}")
    if not added:
        return added

    REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = None
    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=REGISTRY_PATH.parent,
            prefix=f".{REGISTRY_PATH.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = Path(fh.name)
            json.dump(registry, fh, indent=2, sort_keys=True)
            fh.write("\n")
        os.replace(tmp_path, REGISTRY_PATH)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
    return added
