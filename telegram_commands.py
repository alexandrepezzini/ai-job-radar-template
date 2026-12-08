import json
import logging
import os

import requests

from core_setup import enforce_private_actions_guard
from i18n import STRINGS


logger = logging.getLogger(__name__)
PROTO = "https://"
TELEGRAM_API = "https://api.telegram.org"
RELEASES_URL = "https://github.com/alexandrepezzini/ai-job-radar-template/releases"
SCHEDULES = {"1x": ((12,), "*"), "2x": ((12, 22), "*"), "weekly": ((12,), "1")}


def chat_strings(prof: dict) -> dict[str, str]:
    language = prof.get("language")
    return STRINGS.get(language, STRINGS["en-US"]) if isinstance(language, str) else STRINGS["en-US"]


def schedule_reply(freq: str, prof: dict) -> str:
    strings = chat_strings(prof)
    utc_hours, cron_day = SCHEDULES[freq]
    offset = prof.get("utc_offset", -3)
    if type(offset) is not int or not -12 <= offset <= 14:
        offset = -3
    local_hours = sorted((hour + offset) % 24 for hour in utc_hours)
    local_times = ", ".join(f"{hour:02d}:17" for hour in local_hours)
    if cron_day == "1":
        day = "tuesday" if utc_hours[0] + offset >= 24 else "monday"
        local_times = strings[f"chat_{day}"].format(times=local_times)
    hours = ",".join(str(hour) for hour in utc_hours)
    cron_line = f"- cron: '17 {hours} * * {cron_day}'"
    return strings["chat_schedule_saved"].format(freq=freq, cron=cron_line, times=local_times, offset=f"{offset:+d}")


def safe_reply(tok: str, cid: str, text: str) -> bool:
    try:
        response = requests.post(
            f"{TELEGRAM_API}/bot{tok}/sendMessage",
            json={"chat_id": cid, "text": text, "link_preview_options": {"is_disabled": True}},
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


def get_updates(tok: str, params: dict) -> list:
    try:
        response = requests.get(
            f"{TELEGRAM_API}/bot{tok}/getUpdates",
            params=params,
            timeout=12,
            allow_redirects=False,
        )
        if response.status_code == 200:
            data = response.json()
            if isinstance(data, dict) and data.get("ok") is True and isinstance(data.get("result"), list):
                return data["result"]
    except (requests.RequestException, ValueError):
        pass
    raise RuntimeError("Telegram getUpdates did not succeed")


def trigger_gh_wf(wf: str) -> bool:
    repo, tok = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_TOKEN", "")
    if not (repo and tok):
        return False
    u = PROTO + ".".join(["api", "github", "com"]) + f"/repos/{repo}/actions/workflows/{wf}/dispatches"
    return requests.post(
        u,
        headers={"Authorization": f"token {tok}", "Accept": "application/vnd.github.v3+json"},
        json={"ref": "main"},
        timeout=10,
    ).status_code in (200, 204)


def handle_command_text(txt: str, prof: dict) -> tuple[bool, str, str]:
    cmd = txt.strip()
    low = cmd.lower()
    if low == "/status":
        reply = (
            f"Status:\n"
            f"Preset: {prof.get('career_preset', 'auto_resume')}\n"
            f"Roles: {', '.join(prof.get('target_titles', []))}\n"
            f"Region: {prof.get('target_region')}\n"
            f"Schedule: {prof.get('schedule', prof.get('frequency'))}\n"
            f"Min Salary: USD {prof.get('min_salary_usd', 0)} | BRL {prof.get('min_salary_brl', 0)}\n"
            f"Min Fit: {prof.get('min_fit_percent', 40)}% | Max Age: {prof.get('max_job_age_days', 30)}d\n"
            f"UTC: {prof.get('utc_offset', -3)} | Window: "
            f"{prof.get('start_hour', 6):02d}h-{prof.get('end_hour', 22):02d}h\n"
            f"Senior Only: {prof.get('senior_only', True)} | LinkedIn Cos: {len(prof.get('network_connections', {}))}"
        )
        return False, reply, ""
    if low in ("/search", "/buscar"):
        return (
            False,
            "Immediate job search triggered!" if trigger_gh_wf("job_monitor.yml") else "Failed to trigger workflow.",
            "",
        )
    if low in ("/audit", "/auditoria"):
        return (
            False,
            "Weekly AI audit triggered!" if trigger_gh_wf("weekly_audit.yml") else "Failed to trigger workflow.",
            "",
        )
    if low in ("/optimize_resume", "/otimizar_curriculo"):
        from resume_optimizer import generate_ats_resume_suggestion

        ok, _detail, _draft = generate_ats_resume_suggestion()
        # Do not expose the resume draft or raw API error details in Telegram.
        key = "chat_resume_generated" if ok else "chat_resume_failed"
        return False, chat_strings(prof)[key], ""
    if low in ("/update", "/atualizar"):
        return False, chat_strings(prof)["chat_update_manual"].format(url=RELEASES_URL), ""
    if low.startswith("/preset "):
        val = cmd[8:].strip().lower()
        if val in ("auto_resume", "support_sre", "software_eng", "cybersecurity", "general_remote"):
            prof["career_preset"] = val
            return True, f"Preset updated: {val}", ""
    for prefix in ("/roles ", "/cargos "):
        if low.startswith(prefix):
            roles = [x.strip().lower()[:60] for x in cmd[len(prefix) :].split(",") if x.strip()][:12]
            if roles:
                prof["target_titles"] = roles
                return True, f"Roles updated: {', '.join(roles)}", ""
    for prefix in ("/region ", "/regiao "):
        if low.startswith(prefix):
            reg = cmd[len(prefix) :].strip()[:100]
            if reg:
                prof["target_region"] = reg
                return True, f"Region updated: {reg}", ""
    for prefix in ("/schedule ", "/frequencia "):
        if low.startswith(prefix):
            freq = cmd[len(prefix) :].strip().lower()
            if freq in SCHEDULES:
                reply = schedule_reply(freq, prof)
                prof["schedule"] = freq
                prof["frequency"] = freq  # Preserve the setting for existing wizard readers.
                return True, reply, ""
    if low.startswith("/salary_usd ") and cmd[12:].strip().isdigit():
        prof["min_salary_usd"] = int(cmd[12:].strip())
        return True, f"Min USD salary updated: {prof['min_salary_usd']}", ""
    if low.startswith("/salary_brl ") and cmd[12:].strip().isdigit():
        prof["min_salary_brl"] = int(cmd[12:].strip())
        return True, f"Min BRL salary updated: {prof['min_salary_brl']}", ""
    if low.startswith("/fit ") and cmd[5:].strip().isdigit():
        prof["min_fit_percent"] = max(10, min(95, int(cmd[5:].strip())))
        return True, f"Min ATS fit updated: {prof['min_fit_percent']}%", ""
    if low.startswith("/age ") and cmd[5:].strip().isdigit():
        prof["max_job_age_days"] = max(1, min(90, int(cmd[5:].strip())))
        return True, f"Max job age updated: {prof['max_job_age_days']} days", ""
    if low.startswith("/timezone "):
        try:
            prof["utc_offset"] = max(-12, min(14, int(cmd[10:].strip())))
            return True, f"UTC offset updated: {prof['utc_offset']}", ""
        except ValueError:
            pass
    if low.startswith("/hours "):
        parts = cmd[7:].strip().split("-")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            prof["start_hour"], prof["end_hour"] = int(parts[0]) % 24, int(parts[1]) % 24
            return True, f"Availability window updated: {prof['start_hour']:02d}:00-{prof['end_hour']:02d}:00", ""
    if low.startswith("/senior "):
        val = cmd[8:].strip().lower()
        if val in ("on", "true", "1", "off", "false", "0"):
            prof["senior_only"] = val in ("on", "true", "1")
            return True, f"Senior only updated: {prof['senior_only']}", ""
    if low in ("/start", "/help", "/ajuda"):
        return (
            False,
            (
                "Commands:\n/status\n/search\n/audit\n/optimize_resume\n/update\n"
                "/preset auto_resume|support_sre|software_eng|cybersecurity|general_remote\n"
                "/roles role1, role2\n/region Worldwide\n/schedule 1x|2x|weekly\n"
                "/salary_usd 4000\n/salary_brl 12000\n/fit 40\n/age 30\n"
                "/timezone -3\n/hours 6-22\n/senior on|off"
            ),
            "",
        )
    return False, "", ""


def legacy_offset() -> int | None:
    # The job monitor owns this file; ChatOps never updates or migrates it in place.
    try:
        with open("seen_jobs.json", encoding="utf-8") as f:
            state = json.load(f)
    except FileNotFoundError:
        return None
    uid = state.get("_tg_offset") if isinstance(state, dict) else None
    return uid + 1 if type(uid) is int and uid >= 0 else None


def process_commands() -> None:
    enforce_private_actions_guard()
    tok = os.environ.get("TELEGRAM_TOKEN", "")
    cid = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not (tok and cid) or not os.path.exists("user_profile.json"):
        return
    with open("user_profile.json", encoding="utf-8") as f:
        prof = json.load(f)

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

    for uid, upd in sorted(updates.items()):
        # A higher offset acknowledges all earlier updates. Process in order and
        # stop on an ambiguous or failed acknowledgement rather than skipping ahead.
        get_updates(tok, {"offset": uid + 1, "limit": 1, "timeout": 0})
        msg = upd.get("message")
        if not isinstance(msg, dict):
            continue
        chat = msg.get("chat")
        txt = msg.get("text")
        if not isinstance(chat, dict) or str(chat.get("id", "")) != cid or not isinstance(txt, str):
            continue
        try:
            updated_profile = prof.copy()
            changed, reply, _ = handle_command_text(txt, updated_profile)
            if changed:
                with open("user_profile.json", "w", encoding="utf-8") as f:
                    json.dump(updated_profile, f, indent=2)
                prof = updated_profile
        except Exception as exc:
            # Exception messages may contain external responses or credential-bearing URLs.
            logger.warning("Telegram command failed (%s)", type(exc).__name__)
            reply = chat_strings(prof)["chat_command_failed"]
        if reply:
            safe_reply(tok, cid, reply)


if __name__ == "__main__":
    process_commands()
