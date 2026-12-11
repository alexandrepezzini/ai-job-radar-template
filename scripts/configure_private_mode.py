"""Import optional sensitive data into a verified private clone."""

import argparse
import csv
import io
import json
import os
import shutil
import subprocess  # nosec B404 -- Only fixed read-only Git commands.
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.configure_private_mode import main as entry_point

    raise SystemExit(entry_point())

from core_setup import (
    MAX_UPLOAD_BYTES,
    RESUME_MAX_CHARS,
    RESUME_PDF_MAX_PAGES,
    TEMPLATE_REPO,
    _extract_pdf,
    _GITHUB_REMOTE,
    _valid_provisioning_token,
    parse_linkedin_connections_csv,
    sanitize_untrusted_text,
    validate_and_extract_upload,
    validate_saved_resume,
)
from matches_export import clean_connection_name
from outbound_https import DirectHTTPSClient, OutboundPolicyError, https_target
from requests import RequestException
from resume_optimizer import UNREDACTED_RESUME_HEADER

_CONNECTIONS_BYTES = 10 * 1024 * 1024
_PROFILE_BYTES = 256 * 1024


class PrivateModeError(ValueError):
    """An error whose message is safe to print."""


def _git_origin() -> str:
    git = shutil.which("git")
    if git is None or not os.path.isabs(git):
        raise PrivateModeError("Git is required.")
    args = ([git, "rev-parse", "--show-toplevel"], [git, "remote", "get-url", "origin"])
    # Fixed argv and absolute executable. Suppress origin-related diagnostics.
    root, origin = (
        subprocess.check_output(  # noqa: S603  # nosec B603
            command, timeout=5, stderr=subprocess.DEVNULL,
        ).decode().strip()
        for command in args
    )
    if not root or Path(root).resolve() != Path.cwd():
        raise PrivateModeError("Run the helper at the root of your private clone.")
    return origin


def _verify_private_origin(repository: str) -> bool:
    token = os.environ.get("PRIVATE_MODE_GITHUB_TOKEN", "").strip()
    if not _valid_provisioning_token(token):
        return False
    allowed = {"api.github.com"}.__contains__
    try:
        url, _, _ = https_target(f"https://api.github.com/repos/{repository}", allowed)
        response = DirectHTTPSClient(allowed).get(
            url, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            timeout=10, allow_redirects=False,
        )
        if response.status_code != 200:
            return False
        data: object = response.json()
    except (RequestException, OutboundPolicyError, OSError, ValueError, RecursionError):
        return False
    return (
        isinstance(data, dict) and data.get("private") is True and data.get("visibility") == "private"
        and isinstance(data.get("full_name"), str) and data["full_name"].casefold() == repository.casefold()
    )


def _read_upload(path: Path, limit: int) -> bytes:
    with path.open("rb") as handle:
        content = handle.read(limit + 1)
    if len(content) > limit:
        raise PrivateModeError("An input file exceeds its size limit.")
    return content


def _named_connections(raw: bytes, filename: str) -> tuple[dict[str, int], dict[str, list[str]]]:
    counts = parse_linkedin_connections_csv(raw, filename)
    text = raw.decode("utf-8-sig", errors="ignore")
    lines = text.splitlines(keepends=True)
    for _index, line in enumerate(lines[:10]):
        if "First Name" in line and "Company" in line:
            break
    else:
        raise PrivateModeError("Connections CSV is missing its header.")
    rows = csv.DictReader(io.StringIO("".join(lines[_index:])))
    if not {"First Name", "Last Name", "Company"}.issubset(rows.fieldnames or ()):
        raise PrivateModeError("Connections CSV requires first name, last name, and company columns.")
    names: dict[str, list[str]] = {}
    for row in rows:
        company = sanitize_untrusted_text((row.get("Company") or "").strip(), max_chars=80)
        if company not in counts:
            continue
        name = clean_connection_name(f"{row.get('First Name') or ''} {row.get('Last Name') or ''}")
        if name:
            contacts = names.setdefault(company, [])
            if len(contacts) < 10 and name not in contacts:
                contacts.append(name)
    return counts, names


def _read_resume(path: Path, *, unredacted: bool) -> str:
    content = _read_upload(path, MAX_UPLOAD_BYTES)
    if not unredacted:
        return validate_and_extract_upload(content, path.name, max_chars=RESUME_MAX_CHARS)
    if path.suffix.lower() == ".pdf" and content.startswith(b"%PDF-"):
        text = _extract_pdf(content, max_pages=RESUME_PDF_MAX_PAGES)
    elif path.suffix.lower() in {".md", ".txt"}:
        text = content.decode("utf-8")
    else:
        raise PrivateModeError("Provide a valid PDF, Markdown, or text résumé.")
    if len(text) > RESUME_MAX_CHARS or not text.strip():
        raise PrivateModeError("The résumé is empty or exceeds the extraction limit.")
    return UNREDACTED_RESUME_HEADER + text.removeprefix(UNREDACTED_RESUME_HEADER)


def _write_private(path: Path, data: str) -> None:
    temporary = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(data)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--connections", type=Path)
    parser.add_argument("--resume", type=Path)
    parser.add_argument("--no-redact", action="store_true")
    args = parser.parse_args(argv)
    if (args.connections is None and args.resume is None) or (args.no_redact and args.resume is None):
        parser.error("Supply --connections or --resume. --no-redact requires --resume.")
    try:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            raise PrivateModeError("Use this helper locally.")
        match = _GITHUB_REMOTE.fullmatch(_git_origin())
        if match is None or match[1].casefold() == TEMPLATE_REPO:
            raise PrivateModeError("Use a private GitHub clone. The template and unknown origins are denied.")
        if not _verify_private_origin(match[1]):
            raise PrivateModeError("Could not verify private origin. Check PRIVATE_MODE_GITHUB_TOKEN access.")
        profile, resume = Path("user_profile.json"), Path("sanitized_resume.md")
        if any(path.is_symlink() or (path.exists() and not path.is_file()) for path in (profile, resume)):
            raise PrivateModeError("Profile and résumé paths must be regular files.")
        saved: object = json.loads(_read_upload(profile, _PROFILE_BYTES)) if profile.exists() else {}
        if not isinstance(saved, dict):
            raise PrivateModeError("The profile must be a JSON object.")
        if args.connections is not None:
            content = _read_upload(args.connections, _CONNECTIONS_BYTES)
            counts, names = _named_connections(content, args.connections.name)
            saved.update(network_connections=counts, network_connection_names=names)
        resume_text = None
        if args.resume is not None:
            resume_text = _read_resume(args.resume, unredacted=args.no_redact)
            validate_saved_resume(resume_text)
            if args.no_redact:
                saved["unredacted_resume"] = True
            else:
                saved.pop("unredacted_resume", None)
        profile_text = json.dumps(saved, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
        if len(profile_text.encode("utf-8")) > _PROFILE_BYTES:
            raise PrivateModeError("The updated profile exceeds its size limit.")
        if args.no_redact:
            print("Warning: the local résumé contains personal information. Do not publish or commit it.")
            _write_private(profile, profile_text)
        if resume_text is not None:
            _write_private(resume, resume_text)
        if not args.no_redact:
            _write_private(profile, profile_text)
        return 0
    except (ValueError, OSError, subprocess.SubprocessError, csv.Error, RecursionError) as exc:
        # File/parser errors can include private paths or data.
        message = str(exc) if isinstance(exc, PrivateModeError) else "Could not safely update private files."
        print(message, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
