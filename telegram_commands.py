import os, json, shutil, subprocess, requests
from core_setup import update_schedule_cron
from setup import register_telegram_menu


PROTO = "https://"
TEMPLATE_URL = PROTO + ".".join(["github", "com"]) + "/alexandrepezzini/ai-job-radar-template.git"
SYNC_PATHS = [
    "config.py", "core_setup.py", "i18n.py", "job_monitor.py", "resume_optimizer.py",
    "setup.py", "telegram_commands.py", "web_setup.py", "weekly_audit.py", "requirements.txt", "tests",
]

def send_reply(tok: str, cid: str, text: str):
    requests.post(PROTO + "api.telegram.org" + f"/bot{tok}/sendMessage", json={"chat_id": cid, "text": text}, timeout=12)

def trigger_gh_wf(wf: str) -> bool:
    repo, tok = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_TOKEN", "")
    if not (repo and tok):
        return False
    u = PROTO + ".".join(["api", "github", "com"]) + f"/repos/{repo}/actions/workflows/{wf}/dispatches"
    return requests.post(u, headers={"Authorization": f"token {tok}", "Accept": "application/vnd.github.v3+json"}, json={"ref": "main"}, timeout=10).status_code in (200, 204)

def sync_from_template() -> bool:
    git_bin = shutil.which("git")
    if not git_bin:
        return False
    try:
        subprocess.run([git_bin, "fetch", TEMPLATE_URL, "main"], check=True, timeout=25)
        subprocess.run([git_bin, "checkout", "FETCH_HEAD", "--"] + SYNC_PATHS, check=True, timeout=25)
        return True
    except Exception:
        return False

def handle_command_text(txt: str, prof: dict) -> tuple[bool, str, str]:
    cmd = txt.strip()
    low = cmd.lower()
    if low == "/status":
        reply = (
            f"Status:\n"
            f"Preset: {prof.get('career_preset', 'auto_resume')}\n"
            f"Roles: {', '.join(prof.get('target_titles', []))}\n"
            f"Region: {prof.get('target_region')}\n"
            f"Schedule: {prof.get('frequency')}\n"
            f"Min Salary: USD {prof.get('min_salary_usd', 0)} | BRL {prof.get('min_salary_brl', 0)}\n"
            f"Min Fit: {prof.get('min_fit_percent', 40)}% | Max Age: {prof.get('max_job_age_days', 30)}d\n"
            f"UTC: {prof.get('utc_offset', -3)} | Window: {prof.get('start_hour', 6):02d}h-{prof.get('end_hour', 22):02d}h\n"
            f"Senior Only: {prof.get('senior_only', True)} | LinkedIn Cos: {len(prof.get('network_connections', {}))}"
        )
        return False, reply, ""
    if low in ("/search", "/buscar"):
        return False, "Immediate job search triggered!" if trigger_gh_wf("job_monitor.yml") else "Failed to trigger workflow.", ""
    if low in ("/audit", "/auditoria"):
        return False, "Weekly AI audit triggered!" if trigger_gh_wf("weekly_audit.yml") else "Failed to trigger workflow.", ""
    if low in ("/optimize_resume", "/otimizar_curriculo"):
        from resume_optimizer import generate_ats_resume_suggestion
        ok, msg_detail = generate_ats_resume_suggestion()
        return ok, msg_detail, ""
    if low in ("/update", "/atualizar"):
        ok = sync_from_template()
        return ok, "Engine updated from official template (your profile, resume, and Secrets were preserved)!" if ok else "Failed to sync updates from template.", ""
    if low.startswith("/preset "):
        val = cmd[8:].strip().lower()
        if val in ("auto_resume", "support_sre", "software_eng", "cybersecurity", "general_remote"):
            prof["career_preset"] = val
            return True, f"Preset updated: {val}", ""
    for prefix in ("/roles ", "/cargos "):
        if low.startswith(prefix):
            roles = [x.strip().lower()[:60] for x in cmd[len(prefix):].split(",") if x.strip()][:12]
            if roles:
                prof["target_titles"] = roles
                return True, f"Roles updated: {', '.join(roles)}", ""
    for prefix in ("/region ", "/regiao "):
        if low.startswith(prefix):
            reg = cmd[len(prefix):].strip()[:100]
            if reg:
                prof["target_region"] = reg
                return True, f"Region updated: {reg}", ""
    for prefix in ("/schedule ", "/frequencia "):
        if low.startswith(prefix):
            freq = cmd[len(prefix):].strip().lower()
            if freq in ("1x", "2x", "weekly"):
                prof["frequency"] = freq
                return True, f"Schedule updated to: {freq}", freq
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
        return False, (
            "Commands:\n/status\n/search\n/audit\n/optimize_resume\n/update\n"
            "/preset auto_resume|support_sre|software_eng|cybersecurity|general_remote\n"
            "/roles role1, role2\n/region Worldwide\n/schedule 1x|2x|weekly\n"
            "/salary_usd 4000\n/salary_brl 12000\n/fit 40\n/age 30\n"
            "/timezone -3\n/hours 6-22\n/senior on|off"
        ), ""
    return False, "", ""

def process_commands():
    tok, cid = os.environ.get("TELEGRAM_TOKEN", ""), str(os.environ.get("TELEGRAM_CHAT_ID", "")).strip()
    if not (tok and cid) or not os.path.exists("user_profile.json"):
        return
    state = {}
    if os.path.exists("seen_jobs.json"):
        with open("seen_jobs.json", encoding="utf-8") as f:
            state = json.load(f)
    register_telegram_menu(tok)
    r = requests.get(PROTO + "api.telegram.org" + f"/bot{tok}/getUpdates", params={"offset": state.get("_tg_offset", 0) + 1, "timeout": 5}, timeout=12)
    if r.status_code != 200:
        return
    with open("user_profile.json", encoding="utf-8") as f:
        prof = json.load(f)
    changed = False
    for upd in (r.json().get("result") or []):
        state["_tg_offset"] = max(state.get("_tg_offset", 0), upd["update_id"])
        msg = upd.get("message") or {}
        if str((msg.get("chat") or {}).get("id", "")) != cid:
            continue
        txt = (msg.get("text") or "").strip()
        upd_prof, reply, new_freq = handle_command_text(txt, prof)
        if new_freq:
            update_schedule_cron(new_freq)
        if upd_prof:
            changed = True
        if reply:
            send_reply(tok, cid, reply)
    if changed:
        with open("user_profile.json", "w", encoding="utf-8") as f:
            json.dump(prof, f, indent=2)
    with open("seen_jobs.json", "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)

if __name__ == "__main__":
    process_commands()