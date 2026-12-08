"""Validation shared by the audit producer and ChatOps approval consumer."""

import re
import unicodedata
from pathlib import Path
from typing import TypedDict

PENDING_ROLES_PATH = Path("state/pending_roles.json")
MAX_PENDING_ROLES = 3
MAX_PENDING_ROLE_LENGTH = 60
_GENERIC_WORDS = frozenset("support lead manager engineer analyst specialist remote senior junior".split())
_ROLE_SEPARATORS = "-/&+"


class PendingRoles(TypedDict):
    suggested_roles: list[str]


def role_identity(title: str) -> str:
    """Compare titles without case, accents, or extra whitespace."""
    folded = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", title).casefold())
    return " ".join("".join(c for c in folded if not unicodedata.category(c).startswith("M")).split())


def validate_role(value: object) -> str | None:
    """Return a canonical proposal, or reject it without trying to repair it."""
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_PENDING_ROLE_LENGTH or not value.isprintable():
        return None
    title = " ".join(unicodedata.normalize("NFKC", value).lower().split())
    if not 1 <= len(title) <= MAX_PENDING_ROLE_LENGTH:
        return None
    if not all(c.isalpha() or c in " " + _ROLE_SEPARATORS for c in title):
        return None
    tokens = title.split()
    words = [token for token in tokens if token not in _ROLE_SEPARATORS]
    if not 2 <= len(words) <= 6 or not title[0].isalpha() or not all(word[0].isalpha() for word in words):
        return None
    components = re.findall(r"[^ /&+\-]+", title)
    if all(role_identity(component) in _GENERIC_WORDS for component in components):
        return None
    return title


def validate_role_suggestions(suggestions: object, current_titles: object) -> list[str]:
    """Filter and deduplicate proposals; never mutate or cap existing titles."""
    if not isinstance(suggestions, list) or not isinstance(current_titles, list):
        return []
    seen = {role_identity(title) for title in current_titles if isinstance(title, str)}
    roles: list[str] = []
    for value in suggestions:
        title = validate_role(value)
        if title is None or (key := role_identity(title)) in seen:
            continue
        seen.add(key)
        roles.append(title)
        if len(roles) == MAX_PENDING_ROLES:
            break
    return roles
