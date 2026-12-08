import json
import logging
import os
import re
import time
from collections.abc import Callable
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

import requests

from core_setup import SCHEDULE_CRONS, enforce_private_actions_guard, parse_utc_offset, schedule_times, utc_offset_label
from i18n import CAREER_PRESET_LABELS, STRINGS
from role_proposals import MAX_PENDING_ROLES, PENDING_ROLES_PATH as PENDING_ROLES_PATH, validate_role_suggestions


logger = logging.getLogger(__name__)
TELEGRAM_API = "https://api.telegram.org"
RELEASES_URL = "https://github.com/alexandrepezzini/ai-job-radar-template/releases"
PROFILE_PATH = Path("user_profile.json")
LIMITS_PATH = Path("state/chatops_limits.json")
PRESETS = tuple(CAREER_PRESET_LABELS)
UPDATE_CONFIRM_SECONDS = 600
UPDATE_PENDING_KEY = "update_requested_at"
UPDATE_CONFIRM = "/update confirm"
ALIASES = {
    "start": "help", "ajuda": "help", "buscar": "search", "auditoria": "audit",
    "otimizar_curriculo": "optimize_resume", "atualizar": "update", "cargos": "roles",
    "regiao": "region", "frequencia": "schedule",
}
USAGE = {
    "status": "", "settings": "", "search": "", "audit": "", "optimize_resume": "", "update": "", "help": "",
    "preset": " " + "|".join(PRESETS), "roles": " {roles}", "region": " {region}",
    "schedule": " " + "|".join(SCHEDULE_CRONS), "salary_usd": " 4000|4,000|4.000", "salary_brl": " 12000|12,000|12.000",
    "fit": " 10-95", "age": " 1-90", "timezone": " -3|5.5|UTC+5:30", "hours": " 6-22",
    "senior": " on|off", "accept_roles": " 1 3", "reject_roles": "",
}
SUPPLIED_ARGS = {command for command, example in USAGE.items() if example}
EXAMPLES = {
    "preset": " support_sre", "roles": " {roles}", "region": " {region}", "schedule": " 2x",
    "salary_usd": " 4000", "salary_brl": " 12000", "fit": " 65", "age": " 14", "timezone": " UTC+5:30",
    "hours": " 6-22", "senior": " on", "accept_roles": " 1 3",
}
DISPATCH = {"search": "job_monitor.yml", "audit": "weekly_audit.yml"}
LONG_LIMITS = {"update", "optimize_resume"}
HOURLY_LIMITS = SUPPLIED_ARGS | set(DISPATCH) | {"reject_roles"}
COMMAND_PATTERN = re.compile(r"/([a-zA-Z0-9_]+)(?:@([a-zA-Z0-9_]{5,32}))?(?=\s|$)")
UTC_OFFSET_ARGUMENT = re.compile(r"(?:UTC)?[+-]?[0-9]{1,2}(?:\.[0-9]+|:[0-9]{2})?", re.IGNORECASE | re.ASCII)


def _chat_locale(prof: dict) -> str:
    language = prof.get("language")
    return language if isinstance(language, str) and language in STRINGS else "en-US"


def chat_strings(prof: dict) -> dict[str, str]:
    return STRINGS[_chat_locale(prof)]


def schedule_reply(freq: str, prof: dict) -> str:
    locale = _chat_locale(prof)
    try:
        offset = parse_utc_offset(prof.get("utc_offset", -3))
    except ValueError:
        offset = -3.0
    utc_times, local_times = schedule_times(freq, offset, locale)
    return STRINGS[locale]["chat_schedule_saved"].format(
        freq=freq, cron=f"- cron: '{SCHEDULE_CRONS[freq]}'",
        utc=utc_times, local=local_times, offset=utc_offset_label(offset),
    )


def safe_reply(tok: str, cid: str, text: str) -> bool:
    try:
        response = requests.post(
            f"{TELEGRAM_API}/bot{tok}/sendMessage",
            json={"chat_id": cid, "text": text[:4000], "link_preview_options": {"is_disabled": True}},
            timeout=12,
            allow_redirects=False,
        )
        if response.status_code == 200 and response.json().get("ok") is True:
            return True
    except Exception:  # noqa: S110
        # The warning below intentionally omits token-bearing URLs and response bodies.
        pass
    logger.warning("Telegram reply was not delivered")
    return False


def telegram_get(tok: str, method: str, params: dict) -> object:
    try:
        response = requests.get(
            f"{TELEGRAM_API}/bot{tok}/{method}", params=params, timeout=12, allow_redirects=False,
        )
        if response.status_code == 200:
            data = response.json()
            if isinstance(data, dict) and data.get("ok") is True:
                return data.get("result")
    except (requests.RequestException, ValueError):
        pass
    return None


def get_updates(tok: str, params: dict) -> list:
    result = telegram_get(tok, "getUpdates", params)
    if isinstance(result, list):
        return result
    raise RuntimeError("Telegram getUpdates did not succeed")


def get_bot_username(tok: str) -> str | None:
    result = telegram_get(tok, "getMe", {})
    username = result.get("username") if isinstance(result, dict) and result.get("is_bot") is True else None
    if isinstance(username, str) and re.fullmatch(r"[a-zA-Z0-9_]{5,32}", username):
        return username.lower()
    logger.warning("Telegram bot username unavailable")
    return None


def trigger_gh_wf(wf: str) -> bool:
    repo, tok = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_TOKEN", "")
    if not tok or not re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+", repo):
        return False
    if repo.endswith(("/.", "/..")) or wf not in DISPATCH.values():
        return False
    return requests.post(
        f"https://api.github.com/repos/{repo}/actions/workflows/{wf}/dispatches",
        headers={"Authorization": f"token {tok}", "Accept": "application/vnd.github.v3+json"},
        json={"ref": "main"},
        timeout=10,
        allow_redirects=False,
    ).status_code in (200, 204)


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            tmp_path = Path(handle.name)
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(tmp_path, path)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def read_json(path: Path, default: Any) -> Any:
    try:
        with path.open(encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return default


def _load_limits(now: int) -> dict:
    state = read_json(LIMITS_PATH, {})
    if not isinstance(state, dict) or set(state) - (LONG_LIMITS | {"hourly", UPDATE_PENDING_KEY}):
        raise ValueError("Invalid ChatOps rate state")
    for key, times in state.items():
        if key == UPDATE_PENDING_KEY:
            if type(times) is not int or times < 0:
                raise ValueError("Invalid ChatOps update timestamp")
            continue
        limit = 10 if key == "hourly" else 1
        if not isinstance(times, list) or len(times) > limit or any(type(t) is not int or t < 0 for t in times):
            raise ValueError("Invalid ChatOps rate timestamps")
        window = 3600 if key == "hourly" else 86400
        state[key] = [t for t in times if now - t < window]
    return state


def _update_reply(arg: str, sent_at: int | None, strings: dict[str, str]) -> str:
    now = int(time.time())
    state = _load_limits(now)
    requested_at = state.get(UPDATE_PENDING_KEY)
    if arg:
        # Telegram may not deliver the message until the next workflow poll.
        # Measure the user's confirmation window by Telegram's message timestamp.
        submitted_at = sent_at if sent_at is not None else now
        if requested_at is None or not (
            requested_at <= submitted_at < requested_at + UPDATE_CONFIRM_SECONDS and submitted_at <= now
        ):
            return strings["chat_update_expired"]
        if state.get("update"):
            return strings["chat_daily_limit"]
        del state[UPDATE_PENDING_KEY]
        state["update"] = [now]
        write_json(LIMITS_PATH, state)
        return strings["chat_update_manual"].format(url=RELEASES_URL)
    if state.get("update"):
        return strings["chat_daily_limit"]
    if requested_at is not None and now < requested_at + UPDATE_CONFIRM_SECONDS:
        return strings["chat_update_pending"].format(confirm=UPDATE_CONFIRM)
    state[UPDATE_PENDING_KEY] = now
    write_json(LIMITS_PATH, state)
    return strings["chat_update_prompt"].format(confirm=UPDATE_CONFIRM)


def reserve_rate_limit(command: str) -> bool:
    if command not in LONG_LIMITS and command not in HOURLY_LIMITS:
        return True
    now = int(time.time())
    state = _load_limits(now)
    bucket = command if command in LONG_LIMITS else "hourly"
    timestamps = state.setdefault(bucket, [])
    if len(timestamps) >= (10 if bucket == "hourly" else 1):
        return False
    # Charge validated attempts before side effects: an ambiguous failure is never retried automatically.
    timestamps.append(now)
    write_json(LIMITS_PATH, state)
    return True


def _short_text(value: str, max_length: int, punctuation: str) -> bool:
    return (
        0 < len(value) <= max_length and any(c.isalpha() for c in value)
        and all(c.isalpha() or c in "0123456789 " + punctuation for c in value)
    )


def _pending_roles() -> list:
    data = read_json(PENDING_ROLES_PATH, {"suggested_roles": []})
    if not isinstance(data, dict) or set(data) != {"suggested_roles"}:
        raise ValueError("Invalid pending roles schema")
    roles = data["suggested_roles"]
    if not isinstance(roles, list) or len(roles) > MAX_PENDING_ROLES:
        raise ValueError("Invalid pending roles list")
    return roles


def _status(prof: dict, strings: dict[str, str]) -> str:
    # Only display named preferences; never render raw profile dictionaries or environment variables.
    roles = prof.get("target_titles")
    visible_roles = [
        role for role in roles if isinstance(role, str) and _short_text(role, 60, "- /&+.#()")
    ] if isinstance(roles, list) else []
    network = prof.get("network_connections")
    preset, region = prof.get("career_preset"), prof.get("target_region")
    schedule = prof.get("schedule") or prof.get("frequency")
    unset = strings["chat_unset"]

    def number(key: str, default: int) -> int:
        value = prof.get(key)
        return value if type(value) is int else default

    offset = prof.get("utc_offset", -3)
    try:
        offset = parse_utc_offset(offset)
    except (ValueError, OverflowError):
        offset = -3.0
    return strings["chat_status"].format(
        preset=preset if preset in PRESETS else "general_remote",
        roles=", ".join(visible_roles) or unset,
        region=region if isinstance(region, str) and _short_text(region, 100, "-,/.'()") else unset,
        schedule=schedule if isinstance(schedule, str) and schedule in SCHEDULE_CRONS else unset,
        usd=number("min_salary_usd", 0), brl=number("min_salary_brl", 0),
        fit=number("min_fit_percent", 40), age=number("max_job_age_days", 30),
        offset=f"{offset:g}", start=number("start_hour", 6), end=number("end_hour", 22),
        senior=strings["chat_off" if prof.get("senior_only") is False else "chat_on"],
        network=len(network) if isinstance(network, dict) else 0,
    )


def _settings(prof: dict, strings: dict[str, str]) -> str:
    channel = prof.get("notification_channel")
    channel_label = (strings["chat_channel_email"] if channel == "email" else
                     "Telegram" if channel == "telegram" else strings["chat_unset"])
    extra = strings["chat_settings_extra"].format(
        language=_chat_locale(prof), channel=channel_label,
        ai=strings["chat_on" if prof.get("gemini_opt_in") is True else "chat_off"],
    )
    return f"{_status(prof, strings)}\n{extra}"


def _profile_changes(command: str, arg: str) -> dict | None:
    val = arg.lower()
    if command == "preset" and val in PRESETS:
        return {"career_preset": val}
    if command == "roles":
        roles = [role.strip() for role in arg.split(",")]
        if len(roles) <= 12 and all(_short_text(role, 60, "- /&+.#()") for role in roles):
            return {"target_titles": [role.lower() for role in roles]}
    if command == "region" and _short_text(arg, 100, "-,/.'()"):
        return {"target_region": arg}
    if command == "schedule" and val in SCHEDULE_CRONS:
        return {"schedule": val, "frequency": val}
    if command in {"salary_usd", "salary_brl"}:
        if re.fullmatch(r"(?:[0-9]{1,9}|[1-9][0-9]{0,2}(?P<sep>[,.])[0-9]{3}(?:(?P=sep)[0-9]{3})?)", arg):
            return {f"min_{command}": int(arg.replace(",", "").replace(".", ""))}
    if command == "timezone" and UTC_OFFSET_ARGUMENT.fullmatch(arg):
        try:
            return {"utc_offset": parse_utc_offset(arg)}
        except ValueError:
            return None
    if command in {"fit", "age"}:
        key, low, high = {
            "fit": ("min_fit_percent", 10, 95), "age": ("max_job_age_days", 1, 90),
        }[command]
        if re.fullmatch(r"[0-9]{1,2}", arg) and low <= int(arg) <= high:
            return {key: int(arg)}
    if command == "hours":
        match = re.fullmatch(r"([0-9]{1,2})-([0-9]{1,2})", arg)
        if match:
            start, end = map(int, match.groups())
            if start <= 23 and end <= 23:
                return {"start_hour": start, "end_hour": end}
    if command == "senior" and val in ("on", "true", "1", "off", "false", "0"):
        return {"senior_only": val in ("on", "true", "1")}
    return None


def _example(template: str, strings: dict[str, str]) -> str:
    return template.format(roles=strings["chat_example_roles"], region=strings["chat_example_region"])


def handle_command_text(
    txt: str, prof: dict, *, reserve: Callable[[str], bool] | None = None, sent_at: int | None = None,
) -> tuple[bool, str, str]:
    """Handle a canonical, authorized command; return profile-changed, reply, and state action."""
    txt = txt.lstrip(" \t")
    match = COMMAND_PATTERN.match(txt)
    if not match or match[2]:
        return False, "", ""
    command = ALIASES.get(match[1].lower(), match[1].lower())
    if command not in USAGE:
        return False, "", ""
    strings = chat_strings(prof)
    usage = (strings["chat_update_usage"].format(confirm=UPDATE_CONFIRM) if command == "update"
             else f"/{command}{_example(USAGE[command], strings)}")
    invalid = (False, strings["chat_usage"].format(usage=usage), "")
    if len(txt) > 4096 or any(not c.isprintable() and c != "\t" for c in txt):
        return invalid
    arg = txt[match.end():].strip(" \t")
    if command == "update":
        if arg.lower() not in {"", "confirm"}:
            return invalid
        return False, _update_reply(arg, sent_at, strings), ""
    if bool(arg) != (command in SUPPLIED_ARGS):
        return invalid

    changes: dict | None = None
    clear_pending = command in {"accept_roles", "reject_roles"}
    added_count = 0
    if clear_pending:
        indexes: list[int] = []
        if command == "accept_roles":
            if not re.fullmatch(r"[1-3](?:[ \t]+[1-3]){0,2}", arg):
                return invalid
            indexes = [int(i) - 1 for i in arg.split()]
            if len(set(indexes)) != len(indexes):
                return invalid
        roles = _pending_roles()
        if not roles:
            return False, strings["chat_no_pending_roles"], ""
        if indexes:
            if max(indexes) >= len(roles):
                return invalid
            original = prof.get("target_titles", [])
            if not isinstance(original, list) or any(not isinstance(role, str) for role in original):
                raise ValueError("Invalid target titles")
            selected = [roles[i] for i in sorted(indexes)]
            added = validate_role_suggestions(selected, original)
            if len(added) != len(selected):
                return False, strings["chat_invalid_proposal"], ""
            added_count = len(added)
            changes = {"target_titles": [*original, *added]}
    elif command in SUPPLIED_ARGS:
        changes = _profile_changes(command, arg)
        if changes is None:
            return invalid

    if reserve is not None and not reserve(command):
        key = "chat_daily_limit" if command in LONG_LIMITS else "chat_hourly_limit"
        return False, strings[key], ""
    if clear_pending:
        if changes is not None:
            prof.update(changes)
        key = "chat_roles_accepted" if added_count else "chat_roles_rejected"
        return changes is not None, strings[key].format(count=added_count), "clear_pending_roles"
    if changes is not None:
        changed = any(prof.get(key) != value or type(prof.get(key)) is not type(value)
                      for key, value in changes.items())
        prof.update(changes)
        if command == "schedule":
            reply = schedule_reply(prof["schedule"], prof)
        else:
            field = strings[f"chat_setting_{command}"]
            value = next(iter(changes.values()))
            if command == "roles":
                value = ", ".join(value)
            elif command == "senior":
                value = strings["chat_on" if value else "chat_off"]
            elif command == "hours":
                value = f"{prof['start_hour']:02d}:00-{prof['end_hour']:02d}:00"
            elif command == "fit":
                value = f"{value}%"
            elif command == "timezone":
                value = utc_offset_label(value)
            reply = strings["chat_setting_saved"].format(field=field, value=value)
        return changed, reply, ""
    if command == "status":
        return False, _status(prof, strings), ""
    if command == "settings":
        return False, _settings(prof, strings), ""
    if command in DISPATCH:
        key = f"chat_{command}_requested" if trigger_gh_wf(DISPATCH[command]) else "chat_dispatch_failed"
        return False, strings[key], ""
    if command == "optimize_resume":
        from resume_optimizer import generate_ats_resume_suggestion

        # This command creates a review draft only. It never replaces the matching profile.
        ok, _detail, _draft = generate_ats_resume_suggestion()
        key = "chat_resume_generated" if ok else "chat_resume_failed"
        return False, strings[key], ""
    examples = "\n".join(f"/{name}{_example(EXAMPLES.get(name, ''), strings)}" for name in USAGE)
    return False, strings["chat_help"].format(examples=examples, confirm=UPDATE_CONFIRM), ""


def legacy_offset() -> int | None:
    # The job monitor owns this file; ChatOps never updates or migrates it in place.
    state = read_json(Path("seen_jobs.json"), {})
    uid = state.get("_tg_offset") if isinstance(state, dict) else None
    return uid + 1 if type(uid) is int and uid >= 0 else None


def authorized_text(upd: dict, expected_id: int) -> str | None:
    if "edited_message" in upd:
        return None
    msg = upd.get("message")
    if not isinstance(msg, dict) or any(
        key.startswith("forward_") or key in {"is_automatic_forward", "sender_chat"} for key in msg
    ):
        return None
    chat, sender = msg.get("chat"), msg.get("from")
    if not isinstance(chat, dict) or not isinstance(sender, dict) or chat.get("type") != "private":
        return None
    if any(type(identity) is not int or identity != expected_id for identity in (chat.get("id"), sender.get("id"))):
        return None
    txt = msg.get("text")
    return txt.lstrip(" \t") if isinstance(txt, str) else None


def process_commands() -> None:
    enforce_private_actions_guard()
    tok = os.environ.get("TELEGRAM_TOKEN", "")
    cid = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not tok or not re.fullmatch(r"[1-9][0-9]{0,15}", cid):
        return
    prof = read_json(PROFILE_PATH, None)
    if prof is None:
        return
    if not isinstance(prof, dict):
        raise ValueError("Invalid ChatOps profile")

    params = {"timeout": 5}
    offset = legacy_offset()
    if offset is not None:
        params["offset"] = offset
    batch = get_updates(tok, params)
    updates: dict[int, dict] = {}
    for upd in batch:
        uid = upd.get("update_id") if isinstance(upd, dict) else None
        if type(uid) is int and uid >= (offset or 0):
            updates.setdefault(uid, upd)

    username: str | None = None
    looked_up_username = False
    expected_id = int(cid)
    for uid, upd in sorted(updates.items()):
        # Confirm in order before side effects and never skip an ambiguous acknowledgement.
        get_updates(tok, {"offset": uid + 1, "limit": 1, "timeout": 0})
        txt = authorized_text(upd, expected_id)
        match = COMMAND_PATTERN.match(txt) if txt is not None else None
        if txt is None or match is None:
            continue
        try:
            suffix = match[2]
            if suffix:
                if not looked_up_username:
                    looked_up_username = True
                    username = get_bot_username(tok)
                if not username or suffix.lower() != username:
                    continue
                txt = f"/{match[1]}{txt[match.end():]}"
            updated_profile = prof.copy()
            sent_at = upd["message"].get("date")
            changed, reply, action = handle_command_text(
                txt, updated_profile, reserve=reserve_rate_limit, sent_at=sent_at if type(sent_at) is int else -1,
            )
            if changed:
                write_json(PROFILE_PATH, updated_profile)
                prof = updated_profile
            if action == "clear_pending_roles":
                # Persist this empty sentinel with the profile in the same workflow state commit.
                write_json(PENDING_ROLES_PATH, {"suggested_roles": []})
        except Exception as exc:
            # Exception messages may contain external responses or credential-bearing URLs.
            logger.warning("Telegram command failed (%s)", type(exc).__name__)
            reply = chat_strings(prof)["chat_command_failed"]
        if reply:
            safe_reply(tok, cid, reply)


if __name__ == "__main__":
    process_commands()
