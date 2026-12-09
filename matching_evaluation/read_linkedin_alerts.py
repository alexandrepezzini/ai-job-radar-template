"""Extract minimal LinkedIn job records from explicit local .eml files, offline."""

import argparse
import json
import os
import re
import stat
import unicodedata
from collections.abc import Iterable, Iterator
from email import policy
from email.message import MIMEPart
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path
from typing import TypedDict
from urllib.parse import urlsplit

MAX_EML_BYTES = 5 * 1024 * 1024
MAX_TITLE_LENGTH = 160
_MAX_LABEL_CHARS = 512
_HOSTS = {"www.linkedin.com", "linkedin.com"}
_JOB_PATH = re.compile(r"/(?:comm/)?jobs/view/(?:[A-Za-z0-9][A-Za-z0-9._-]*-)?([0-9]{1,20})/?")
_GENERIC_LABEL = re.compile(
    r"(?:view|see|show|browse|find|explore|open)\s+"
    r"(?:this|all|more|jobs?|roles?|positions?|opportunit(?:y|ies)|details|listings?|on linkedin)\b.*|"
    r"(?:apply|click|tap)\b.*|(?:learn|read)\s+more\b.*|"
    r"(?:(?:jobs?|roles?|positions?|opportunit(?:y|ies))(?:\s+(?:alerts?|details?|recommendations?))?)|"
    r"(?:job alerts?\s*:.*|recommended for you|jobs? for you|new jobs?|"
    r"linkedin(?: jobs?(?: alerts?)?)?|view|see|open|details|more|here|"
    r"unknown|not (?:available|provided)|n/?a|untitled|"
    r"ver vaga|ver vagas|ver detalhes|saiba mais|candidatar-se|ver empleo|ver empleos|más información)",
    re.IGNORECASE,
)
_PRIVATE_OR_URL = re.compile(r"[@]|(?:https?://|www\.)|^(?:hi|hello|dear|olá|hola)[\s,!:]", re.IGNORECASE)
_INERT = {
    "head", "script", "style", "template", "title", "noscript", "textarea", "iframe", "xmp", "plaintext",
    "svg", "math", "object", "canvas", "select",
}
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
_LABEL_BREAK = {"br", "hr", "p", "div", "section", "article", "table", "tr", "td", "ul", "ol", "li"}
_HIDDEN_STYLE = re.compile(r"(?:display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse))\b", re.IGNORECASE)


class Job(TypedDict):
    title: str | None
    id: str
    url: str


def _job_id(href: str) -> str | None:
    if len(href) > 8192 or any(c.isspace() or ord(c) < 32 or c in "\\\x7f" for c in href):
        return None
    try:
        url = urlsplit(href)
    except ValueError:
        return None
    # Compare the entire authority so credentials, ports, and lookalike domains are rejected.
    if url.scheme != "https" or url.netloc.lower() not in _HOSTS:
        return None
    match = _JOB_PATH.fullmatch(url.path)
    return (match[1].lstrip("0") or None) if match else None


def _title(label: str) -> str | None:
    if "\ufffd" in label or any(unicodedata.category(c).startswith("C") and not c.isspace() for c in label):
        return None
    title = " ".join(label.split())
    if not title or len(title) > MAX_TITLE_LENGTH or not any(c.isalpha() for c in title):
        return None
    if _GENERIC_LABEL.fullmatch(title.strip(" .!?…:›»→")) or _PRIVATE_OR_URL.search(title):
        return None
    return title


class _JobAnchors(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.jobs: dict[str, str | None] = {}
        self._ignored: list[str] = []
        self._id: str | None = None
        self._label = ""
        self._label_usable = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        hidden = (
            tag in _INERT
            or "hidden" in attributes
            or (attributes.get("aria-hidden") or "").strip().lower() == "true"
            or _HIDDEN_STYLE.search(attributes.get("style") or "") is not None
        )
        if self._ignored or hidden:
            if tag == "a":
                self._label_usable = False
            if tag not in _VOID:
                self._ignored.append(tag)
            return
        if tag == "a":
            # Never transfer the label of an unclosed anchor to a subsequent anchor.
            hrefs = [value for name, value in attrs if name == "href"]
            self._id = _job_id(hrefs[0] or "") if len(hrefs) == 1 else None
            self._label = ""
            self._label_usable = self._id is not None
            if self._id is not None:
                self.jobs.setdefault(self._id, None)
        elif tag in _LABEL_BREAK:
            # A whole card linked as an anchor is not a reliable title label.
            self._label_usable = False

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # HTML ignores a self-closing slash on non-void elements.
        self.handle_starttag(tag, attrs)

    def handle_data(self, data: str) -> None:
        if self._ignored or not self._label_usable:
            return
        if len(self._label) + len(data) > _MAX_LABEL_CHARS:
            self._label_usable = False
        else:
            self._label += data

    def handle_endtag(self, tag: str) -> None:
        if self._ignored:
            if self._ignored[-1] == tag:
                self._ignored.pop()
            return
        if tag == "a" and self._id is not None:
            if self._label_usable and self.jobs[self._id] is None:
                self.jobs[self._id] = _title(self._label)
            self._id = None
            self._label_usable = False


def _html_bodies(message: MIMEPart) -> Iterator[str]:
    pending = [message]
    while pending:
        part = pending.pop()
        if part.get_content_disposition() not in {None, "inline"} or part.get_filename() is not None:
            continue
        content_type = part.get_content_type()
        if content_type.startswith("multipart/"):
            pending.extend(reversed(list(part.iter_parts())))
        elif content_type == "text/html":
            # Do not enter message/rfc822 or other encapsulated messages.
            try:
                text = part.get_content()
            except (LookupError, UnicodeError):
                continue
            if isinstance(text, str):
                yield text


def parse_eml(data: bytes) -> list[Job]:
    """Parse one synthetic or exported message in memory; no text/plain fallback."""
    if len(data) > MAX_EML_BYTES:
        raise ValueError("An .eml input exceeds the 5 MiB limit.")
    jobs: dict[str, str | None] = {}
    try:
        message = BytesParser(policy=policy.default).parsebytes(data)
        for body in _html_bodies(message):
            parser = _JobAnchors()
            try:
                parser.feed(body)
                parser.close()
            except (AssertionError, ValueError):
                continue  # Discard HTML the stdlib parser cannot safely interpret.
            for job_id, title in parser.jobs.items():
                if jobs.get(job_id) is None:
                    jobs[job_id] = title
    except (ValueError, RecursionError) as exc:
        raise ValueError("An .eml input could not be parsed.") from exc
    return [Job(title=title, id=job_id, url=f"https://www.linkedin.com/jobs/view/{job_id}")
            for job_id, title in jobs.items()]


def _read_eml(source: str | os.PathLike[str]) -> bytes:
    raw_path = os.fspath(source)
    path = Path(raw_path)
    if path.suffix.lower() != ".eml" or raw_path.startswith(("//", "\\\\")) or "://" in raw_path:
        raise ValueError("Only explicit local .eml paths are accepted.")
    # Reject pipes/devices; nonblocking open avoids waiting on a FIFO before fstat.
    if not path.is_file():
        raise ValueError("Each input must be a regular .eml file.")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(descriptor, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Each input must be a regular .eml file.")
        if info.st_size > MAX_EML_BYTES:
            raise ValueError("An .eml input exceeds the 5 MiB limit.")
        return handle.read(MAX_EML_BYTES + 1)


def read_linkedin_alerts(paths: Iterable[str | os.PathLike[str]]) -> list[Job]:
    """Read explicit local paths, deduping in input order with the first usable title."""
    jobs: dict[str, Job] = {}
    for path in paths:
        for job in parse_eml(_read_eml(path)):
            if job["id"] not in jobs or jobs[job["id"]]["title"] is None:
                jobs[job["id"]] = job
    return list(jobs.values())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("eml", nargs="+", help="explicit local .eml path (up to 5 MiB per file)")
    args = parser.parse_args(argv)
    try:
        jobs = read_linkedin_alerts(args.eml)
    except OSError:
        parser.error("An .eml input could not be read.")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(jobs, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
