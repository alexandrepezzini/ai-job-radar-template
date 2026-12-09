import os
import json
import getpass
import warnings
import smtplib
import sys
import requests
from email.message import EmailMessage
from core_setup import (
    MAX_UPLOAD_BYTES,
    RESUME_MAX_CHARS,
    validate_and_extract_upload,
    validate_saved_resume,
    extract_recent_roles,
    infer_experience_and_skills,
    parse_utc_offset,
    schedule_label,
    SCHEDULE_CRONS,
    WIZARD_UTC_OFFSETS,
    WIZARD_DEFAULT_OFFSETS,
    utc_offset_label,
    verify_private_repo_guard,
    update_schedule_cron,
    toggle_audit_schedule,
    push_secrets_and_trigger,
)
from i18n import CAREER_PRESET_LABELS, STRINGS
from provisioning_strings import PROVISIONING_STRINGS, provisioning_messages
from resume_optimizer import GEMINI_OPT_IN_FIELD

PROTO = "https://"

GEMINI_SETUP_STRINGS = {
    "en-US": {
        "gem": "Gemini API key (optional)",
        "h_gem": "AI features send sanitized résumé and Growth text, plus weekly audit data, to Google Gemini.",
        "gem_consent": "Enable Gemini for weekly role suggestions and résumé drafting",
    },
    "pt-BR": {
        "gem": "Chave da API do Gemini (opcional)",
        "h_gem": (
            "A IA envia currículo e realizações sanitizados, além de dados da auditoria, ao Google Gemini."
        ),
        "gem_consent": "Ativar Gemini para sugestões semanais de cargos e elaboração de currículos",
    },
    "es-MX": {
        "gem": "Clave de la API de Gemini (opcional)",
        "h_gem": (
            "La IA envía textos saneados del currículum y los logros, además de datos de auditoría, a Google Gemini."
        ),
        "gem_consent": "Activar Gemini para sugerencias semanales de puestos y borradores de currículum",
    },
}


def read_and_sanitize_doc(file_path: str, *, growth: bool = False) -> str:
    p = os.path.expanduser(file_path.strip().strip("'\""))
    if not p or not os.path.exists(p):
        return ""
    with open(p, "rb") as f:
        return validate_and_extract_upload(f.read(MAX_UPLOAD_BYTES + 1), p, max_chars=RESUME_MAX_CHARS, growth=growth)


BOT_COMMANDS = [
    {"command": "status", "description": "Show current roles, schedule, and filters"},
    {"command": "settings", "description": STRINGS["en-US"]["chat_menu_settings"]},
    {"command": "search", "description": "Trigger immediate job search in the cloud"},
    {"command": "audit", "description": "Run weekly AI funnel audit & role discovery"},
    {"command": "optimize_resume", "description": "Generate a resume draft from your saved profile"},
    {"command": "update", "description": STRINGS["en-US"]["chat_menu_update"]},
    {
        "command": "preset",
        "description": "Set career track (auto_resume, support_sre, software_eng, cybersecurity, general_remote)",
    },
    {"command": "roles", "description": "Update target roles (e.g. /roles Role 1, Role 2)"},
    {"command": "region", "description": "Update remote region (e.g. /region Worldwide)"},
    {"command": "schedule", "description": "Set search frequency (1x, 2x, weekly)"},
    {"command": "salary_usd", "description": "Set min monthly USD salary (0 = any)"},
    {"command": "salary_brl", "description": "Set min monthly BRL salary (0 = any)"},
    {"command": "fit", "description": "Set minimum radar match for alerts (10-95%)"},
    {"command": "age", "description": "Set max job age in days (1-90)"},
    {"command": "timezone", "description": "Set local UTC offset (e.g. -3, -5, -6)"},
    {"command": "hours", "description": "Set availability window (e.g. 6-22)"},
    {"command": "senior", "description": "Filter senior roles only (on/off)"},
    {"command": "help", "description": "Show all available ChatOps commands"},
]


def register_telegram_menu(token: str) -> None:
    try:
        requests.post(
            PROTO + "api.telegram.org" + f"/bot{token}/setMyCommands", json={"commands": BOT_COMMANDS}, timeout=10
        )
    except Exception:
        # Registering the menu is optional; the request URL contains the bot token.
        return


def test_telegram(token: str, chat_id: str) -> bool:
    try:
        r = requests.post(
            PROTO + "api.telegram.org" + f"/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": "✅ AI Job Radar connected! Tap Menu or type / to see all commands."},
            timeout=12,
        )
        if r.status_code == 200:
            register_telegram_menu(token)
            return True
        return False
    except Exception:
        return False


def test_email(user: str, app_pass: str) -> bool:
    try:
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = "✅ AI Job Radar connected!", user, user
        msg.set_content("Email alert channel verified successfully.")
        with smtplib.SMTP_SSL(".".join(["smtp", "gmail", "com"]), 465, timeout=15) as s:
            s.login(user, app_pass)
            s.send_message(msg)
        return True
    except Exception:
        return False


def _read_secret(prompt: str) -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt).strip()
        except getpass.GetPassWarning:
            raise SystemExit("A terminal with hidden input is required for secrets.") from None


def _heading(text: str) -> str:
    if os.environ.get("NO_COLOR") or not sys.stdout.isatty():
        return text
    return f"\x1b[1;36m{text}\x1b[0m"


def run_wizard() -> None:
    lang = {"1": "en-US", "2": "pt-BR", "3": "es-MX"}.get(
        input(STRINGS["en-US"]["cli_language_prompt"]).strip(), "en-US"
    )
    t = STRINGS[lang]
    title = _heading(f"=== {t['title']} ===")
    print(f"\n{title}\n{t['warn']}\n")
    gh_text = PROVISIONING_STRINGS[lang]
    print(gh_text["pat_hint"])
    token = _read_secret(f"{gh_text['pat_label']}: ")
    if token and not verify_private_repo_guard(token):
        print(gh_text["pat_denied"])
        return
    try:
        full = read_and_sanitize_doc(input(f"1. {t['cv']}: "))
        gr = read_and_sanitize_doc(input(f"2. {t['gr']}: "), growth=True)
        if gr:
            full += "\n\n## Growth & Achievements\n" + gr
        resume_text = "# Sanitized Professional Profile\n\n" + full + "\n"
        validate_saved_resume(resume_text)
    except ValueError as err:
        raise SystemExit(str(err)) from None
    with open("sanitized_resume.md", "w", encoding="utf-8", newline="\n") as f:
        f.write(resume_text)
    preset_options = {str(i): preset for i, preset in enumerate(CAREER_PRESET_LABELS, 1)}
    choices = " | ".join(f"[{i}] {t[CAREER_PRESET_LABELS[preset]]}" for i, preset in preset_options.items())
    choice = input(f"3. {t['preset']} {choices}: ").strip()
    preset = preset_options.get(choice, "auto_resume")
    sug = extract_recent_roles(full) if preset == "auto_resume" else []
    raw_t = input(f"4. {t['roles']} [{', '.join(sug)}]: ").strip()
    titles = [x.strip().lower() for x in (raw_t or ",".join(sug)).split(",") if x.strip()]
    geo = input(f"5. {t['geo']}: ").strip() or "Worldwide"
    default_offset = WIZARD_DEFAULT_OFFSETS[lang]
    offsets = " / ".join(utc_offset_label(value) for value in WIZARD_UTC_OFFSETS)
    while True:
        raw_offset = input(f"6. {t['utc']} ({offsets}) [{default_offset}]: ").strip()
        try:
            offset = parse_utc_offset(raw_offset or default_offset)
            break
        except ValueError:
            print(t["utc_invalid"])
    for key in SCHEDULE_CRONS:
        print(f"  {key}: {schedule_label(key, offset, lang)}")
    freq = input(f"{t['freq']} [1x]: ").strip()
    if freq not in SCHEDULE_CRONS:
        freq = "1x"
    ch = "email" if input(f"7. {t['chan']} [1] Telegram | [2] Email: ").strip() == "2" else "telegram"
    cid = input("Gmail: ").strip() if ch == "email" else _read_secret("Telegram Token (@BotFather): ")
    csec = (
        _read_secret("Gmail App Password: ").replace(" ", "")
        if ch == "email"
        else input("Telegram Chat ID (@userinfobot): ").strip()
    )
    gem_text = GEMINI_SETUP_STRINGS[lang]
    print(gem_text["h_gem"])
    gemini_opt_in = input(f"{gem_text['gem_consent']}? [y/s/N]: ").strip().lower() in ("y", "s")
    gkey = _read_secret(f"{gem_text['gem']}: ") if gemini_opt_in else ""
    update_schedule_cron(freq)
    toggle_audit_schedule(gemini_opt_in)
    ok = test_email(cid, csec) if ch == "email" else test_telegram(cid, csec)
    sec = (
        {"GMAIL_USER": cid, "GMAIL_APP_PASSWORD": csec}
        if ch == "email"
        else {"TELEGRAM_TOKEN": cid, "TELEGRAM_CHAT_ID": csec}
    )
    if gkey:
        sec["GEMINI_API_KEY"] = gkey
    prof_data = {
        "language": lang,
        "career_preset": preset,
        "notification_channel": ch,
        "target_titles": titles,
        "target_region": geo,
        "frequency": freq,
        "schedule": freq,
        GEMINI_OPT_IN_FIELD: gemini_opt_in,
        "experience_years": infer_experience_and_skills(full),
        "utc_offset": offset,
    }
    with open("user_profile.json", "w", encoding="utf-8") as f:
        json.dump(prof_data, f, indent=2)
    print(f"Notification test: {'OK' if ok else 'Check credentials'}")
    if not token:
        print(gh_text["pat_manual"])
        return
    workflows = []
    print(gh_text["pat_run_warning"])
    if input(gh_text["pat_run"]).strip().lower() in ("y", "s"):
        workflows = ["job_monitor.yml", "weekly_audit.yml"] if gemini_opt_in else ["job_monitor.yml"]
    gh = push_secrets_and_trigger(sec, workflows, token=token)
    for message in provisioning_messages(lang, gh):
        print(message)


if __name__ == "__main__":
    run_wizard()
