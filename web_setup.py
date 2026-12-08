import os
import json
import html
import webbrowser
import subprocess
import hmac
import secrets
from email import policy
from email.message import MIMEPart
from email.parser import BytesParser
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import cast
from urllib.parse import parse_qs
from i18n import STRINGS, WIZARD_SECURITY_STRINGS as SETUP_STRINGS
from core_setup import (
    validate_and_extract_upload,
    extract_recent_roles,
    infer_experience_and_skills,
    parse_linkedin_connections_csv,
    verify_private_repo_guard,
    update_schedule_cron,
    toggle_audit_schedule,
    push_secrets_and_trigger,
)
from setup_wizard import test_telegram, test_email
from resume_optimizer import generate_ats_resume_suggestion


def _setup_strings(locale):
    return {**SETUP_STRINGS[locale], **STRINGS[locale]}


def _token_matches(candidate, expected):
    # HTTP headers and query strings can contain non-ASCII text; compare_digest
    # raises on such strings rather than treating them as mismatches.
    return bool(candidate and candidate.isascii() and hmac.compare_digest(candidate, expected))


def _host_ok(handler):
    port = handler.server.server_port
    hosts = handler.headers.get_all("Host", [])
    return len(hosts) == 1 and hosts[0].lower() in (f"127.0.0.1:{port}", f"localhost:{port}")


def _authorized(handler):
    if not _host_ok(handler):
        return False
    tokens = handler.headers.get_all("X-Setup-Token", [])
    if len(tokens) != 1 or not _token_matches(tokens[0], handler.server.setup_token):
        return False
    origins = handler.headers.get_all("Origin", [])
    if origins and origins != [f"http://{handler.headers['Host'].lower()}"]:
        return False
    return handler.headers.get_all("Sec-Fetch-Site", []) in ([], ["same-origin"], ["none"])


class SetupServer(HTTPServer):
    def __init__(self, server_address):
        self.setup_token = secrets.token_urlsafe(32)
        super().__init__(server_address, SetupHandler)


JS_BLOCK = """<script nonce="__NONCE__">
const SETUP_TOKEN=__SETUP_TOKEN__;
function setupPost(path,body){
  return fetch(path,{method:'POST',headers:{'X-Setup-Token':SETUP_TOKEN},body,mode:'same-origin',redirect:'error'});
}
async function runOptimizeOnly(){
  const live=document.getElementById('live-msg');
  const btn=document.getElementById('btn-opt-only');
  const gk=document.getElementById('quick_gemini_key').value.trim();
  if(!HAS_CV&&!document.getElementById('cv_file').files.length){live.style.color='#b91c1c';live.textContent='Please select your Resume PDF first.';return;}
  if(!gk){live.style.color='#b91c1c';live.textContent='Please enter your Gemini API Key to generate the ATS resume draft.';document.getElementById('quick_gemini_key').focus();return;}
  const orig=btn.textContent;btn.disabled=true;btn.setAttribute('aria-busy','true');btn.textContent='Generating ATS Resume...';
  live.style.color='#1b365d';live.textContent='Merging Resume + Growth with Gemini...';
  try{
    const fd=new FormData();
    if(document.getElementById('cv_file').files[0])fd.append('cv_file',document.getElementById('cv_file').files[0]);
    if(document.getElementById('growth_file').files[0])fd.append('growth_file',document.getElementById('growth_file').files[0]);
    fd.append('gemini_key',gk);
    const res=await setupPost('/optimize-resume-only',fd);
    const d=await res.json();
    live.style.color=res.ok?'#15803d':'#b91c1c';
    live.textContent=d.message||d.error||'Done.';
    if(res.ok&&d.content){
      document.getElementById('opt-preview-text').value=d.content;
      document.getElementById('opt-preview-box').hidden=false;
    }
  }catch(e){live.style.color='#b91c1c';live.textContent='Request failed.';}
  finally{btn.disabled=false;btn.removeAttribute('aria-busy');btn.textContent=orig;}
}
async function adoptOptimizedResume(){
  const live=document.getElementById('live-msg');
  const btn=document.getElementById('btn-adopt');
  btn.disabled=true;btn.textContent='Applying...';
  try{
    const res=await setupPost('/apply-optimized-resume');
    const d=await res.json();
    live.style.color=res.ok?'#15803d':'#b91c1c';
    live.textContent=d.message||d.error||'Updated!';
  }catch(e){live.style.color='#b91c1c';live.textContent='Failed to apply.';}
  finally{btn.disabled=false;btn.textContent='Use This Optimized Resume as My Active Profile';}
}

const HAS_CV=__HAS_CV__;const HAS_PROF=__HAS_PROF__;const I18N=__I18N__;let CUR_STEP=1;
const MAP=[['ui-title','title'],['ui-warn','warn'],['leg-1','s1'],['h-cv','h_cv'],['lbl-gr','gr'],['h-gr','h_gr'],['leg-2','s2'],['lbl-preset','preset'],['lbl-roles','roles'],['lbl-geo','geo'],['h-geo','h_geo'],['lbl-freq','freq'],['lbl-utc','utc'],['lbl-ws','win_s'],['lbl-we','win_e'],['h-win','h_win'],['leg-3','s3'],['lbl-chan','chan'],['lbl-gem','gem'],['h-gem','h_gem'],['lbl-run','run'],['btn-n2','next2'],['btn-n3','next3'],['btn-p1','prev'],['btn-p2','prev'],['btn-save','save'],['ui-help','help'],['ui-credits','credits']];
function setLang(l){
  const d=I18N[l]||I18N['en-US'];
  MAP.forEach(([id,k])=>{const el=document.getElementById(id);if(el)el.textContent=d[k];});
  document.getElementById('lbl-cv').textContent=HAS_CV?d.cv_opt:d.cv;
  const po=document.getElementById('career_preset').options;[d.p_auto,d.p_sup,d.p_swe,d.p_sec,d.p_gen].forEach((t,i)=>po[i].text=t);
  const fo=document.getElementById('freq').options;[d.f1,d.f2,d.fw].forEach((t,i)=>fo[i].text=t);
  const co=document.getElementById('channel').options;[d.c_tg,d.c_em].forEach((t,i)=>co[i].text=t);
  if(!HAS_PROF){document.getElementById('utc_offset').value=(l==='pt-BR'?'-3':(l==='es-MX'?'-6':'-5'));}
  updateProg(CUR_STEP);
}
function updateProg(n){
  const d=I18N[document.getElementById('lang-sel').value]||I18N['en-US'];
  const pct=n===1?33:(n===2?66:100);
  document.getElementById('pfill').style.width=pct+'%';
  document.getElementById('step-label').textContent=d.step_tpl.replace('{n}',n);
  document.getElementById('pct-label').textContent=d.pct_tpl.replace('{p}',pct);
  const pb=document.getElementById('pbar');pb.setAttribute('aria-valuenow',pct);pb.setAttribute('aria-valuetext',d.step_tpl.replace('{n}',n)+', '+d.pct_tpl.replace('{p}',pct));
}
async function goStep(n){
  const live=document.getElementById('live-msg');live.textContent='';
  if(n===2&&!HAS_CV&&!document.getElementById('cv_file').files.length){live.textContent='Please select your Resume PDF before continuing.';document.getElementById('cv_file').focus();return;}
  if(n===2&&(document.getElementById('cv_file').files.length||document.getElementById('connections_file').files.length)){
    const btn=document.getElementById('btn-n2');const origTxt=btn.textContent;
    btn.disabled=true;btn.setAttribute('aria-busy','true');btn.textContent='Analyzing documents...';
    live.style.color='#1b365d';live.textContent='Reading & sanitizing your Resume, Growth file, and LinkedIn connections...';
    try{
      const fd=new FormData();
      if(document.getElementById('cv_file').files[0])fd.append('cv_file',document.getElementById('cv_file').files[0]);
      if(document.getElementById('growth_file').files[0])fd.append('growth_file',document.getElementById('growth_file').files[0]);
      if(document.getElementById('connections_file').files[0])fd.append('connections_file',document.getElementById('connections_file').files[0]);
      const res=await setupPost('/preview-roles',fd);
      const d=await res.json();
      if(!res.ok){live.style.color='#b91c1c';live.textContent=d.error||'Upload validation failed.';return;}
      if(d.roles&&d.roles.length)document.getElementById('titles').value=d.roles.join(', ');
      live.textContent=d.summary||'Documents processed and sanitized!';
    }catch(e){live.style.color='#b91c1c';live.textContent='Warning: Could not auto-extract roles, please enter them below.';}
    finally{btn.disabled=false;btn.removeAttribute('aria-busy');btn.textContent=origTxt;}
  }
  CUR_STEP=n;[1,2,3].forEach(i=>document.getElementById('step-'+i).hidden=(i!==n));updateProg(n);document.getElementById('leg-'+n).focus();
}
function toggleChannel(){
  const em=document.getElementById('channel').value==='email';
  document.getElementById('lbl-id').textContent=em?'Gmail Address':'Telegram Token (@BotFather)';
  document.getElementById('lbl-sec').textContent=em?'Gmail App Password (16 chars)':'Telegram Chat ID (@userinfobot)';
  document.getElementById('cred_id').type=em?'email':'password';document.getElementById('cred_secret').type=em?'password':'text';
}
async function onSaveSubmit(event){
  event.preventDefault();
  const b=document.getElementById('btn-save');
  const live=document.getElementById('live-msg');
  const d=I18N[document.getElementById('lang-sel').value]||I18N['en-US'];
  if(b.disabled)return;
  b.disabled=true;b.setAttribute('aria-busy','true');b.textContent=d.saving;
  live.textContent=d.saving;
  let saved=false;
  try{
    const res=await setupPost('/',new FormData(event.currentTarget));
    if(!res.ok){
      const error=(res.headers.get('Content-Type')||'').includes('application/json') ? await res.json() : {};
      live.style.color='#b91c1c';live.textContent=error.error||d.setup_save_failed;
      return;
    }
    const main=document.querySelector('main');
    main.innerHTML=await res.text();
    const heading=main.querySelector('h2');
    heading.tabIndex=-1;heading.focus();saved=true;
  }catch(e){live.style.color='#b91c1c';live.textContent=d.setup_save_failed;}
  finally{if(!saved){b.disabled=false;b.removeAttribute('aria-busy');b.textContent=d.save;b.focus();}}
}
const langSelect=document.getElementById('lang-sel');
langSelect.addEventListener('change',()=>setLang(langSelect.value));
document.getElementById('channel').addEventListener('change',toggleChannel);
document.getElementById('quick_gemini_key').addEventListener('input',event=>{
  document.getElementById('gemini_key').value=event.target.value;
});
document.getElementById('btn-opt-only').addEventListener('click',runOptimizeOnly);
document.getElementById('btn-adopt').addEventListener('click',adoptOptimizedResume);
document.getElementById('btn-copy').addEventListener('click',()=>{
  navigator.clipboard.writeText(document.getElementById('opt-preview-text').value);
});
for(const [id,step] of [['btn-n2',2],['btn-p1',1],['btn-n3',3],['btn-p2',2]]){
  document.getElementById(id).addEventListener('click',()=>goStep(step));
}
document.getElementById('wiz-form').addEventListener('submit',onSaveSubmit);
setLang(langSelect.value);
</script>"""


def render_html(setup_token: str, nonce: str) -> str:
    has_cv = os.path.exists("sanitized_resume.md")
    has_prof = os.path.exists("user_profile.json")
    prof = json.load(open("user_profile.json", encoding="utf-8")) if has_prof else {}
    titles_v = html.escape(", ".join(prof.get("target_titles", [])))
    geo_v = html.escape(prof.get("target_region", "Worldwide"))
    freq_v, preset_v, ch_v = (
        prof.get("frequency", "1x"),
        prof.get("career_preset", "auto_resume"),
        prof.get("notification_channel", "telegram"),
    )
    utc_v = int(prof.get("utc_offset", -5))
    gem_active = bool(prof.get("gemini_enabled"))
    cv_badge = (
        '<div class="ok-box">Previous profile found (<code>sanitized_resume.md</code>). Upload a new PDF only to replace it.</div>'
        if has_cv
        else ""
    )
    localized = {locale: _setup_strings(locale) for locale in SETUP_STRINGS}
    js_ready = (
        JS_BLOCK.replace("__HAS_CV__", str(has_cv).lower())
        .replace("__HAS_PROF__", str(has_prof).lower())
        .replace("__NONCE__", html.escape(nonce))
        .replace("__SETUP_TOKEN__", json.dumps(setup_token).replace("<", "\\u003c"))
        .replace("__I18N__", json.dumps(localized).replace("<", "\\u003c"))
    )
    ai_url = ".".join(["aistudio", "google", "com"]) + "/api-keys"
    cc_url = "https://" + ".".join(["creativecommons", "org"]) + "/licenses/by/4.0/"
    hrs_s = "".join(
        f'<option value="{h}" {"selected" if int(prof.get("start_hour", 6)) == h else ""}>{h:02d}:00</option>'
        for h in range(24)
    )
    hrs_e = "".join(
        f'<option value="{h}" {"selected" if int(prof.get("end_hour", 22)) == h else ""}>{h:02d}:00</option>'
        for h in range(24)
    )
    lang_v = prof.get("language", "en-US")

    # This renders HTML form controls and CSS, not SQL.
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AI Job Radar</title><style nonce="{html.escape(nonce)}">
:root{{--navy:#1b365d;--bg:#f8fafc;--text:#0f172a;--muted:#475569;--border:#94a3b8}}body{{font-family:system-ui,sans-serif;max-width:660px;margin:24px auto;padding:16px;background:var(--bg);color:var(--text);line-height:1.5}}
.card{{background:#fff;padding:24px;border-radius:12px;box-shadow:0 2px 12px rgba(0,0,0,.08)}}.prog-wrap{{background:#e2e8f0;height:10px;border-radius:999px;overflow:hidden;margin:8px 0 4px}}
.prog-bar{{background:var(--navy);height:100%;width:33%;transition:width .25s}}.prog-meta{{display:flex;justify-content:space-between;font-size:.88rem;color:var(--muted);font-weight:600;margin-bottom:16px}}
fieldset{{border:0;padding:0;margin:0}}fieldset[hidden]{{display:none}}legend{{font-size:1.15rem;font-weight:700;color:var(--navy);margin-bottom:8px}}
label{{display:block;font-weight:600;margin-top:14px}}.hint{{display:block;font-size:.85rem;color:var(--muted);margin-top:2px}}
input,select{{width:100%;padding:10px;margin-top:6px;border:2px solid var(--border);border-radius:6px;font-size:1rem;box-sizing:border-box;background:#fff}}
input:focus-visible,select:focus-visible,button:focus-visible{{outline:3px solid #2563eb;outline-offset:2px}}.nav{{display:flex;justify-content:space-between;gap:12px;margin-top:22px}}
button{{padding:11px 20px;background:var(--navy);color:#fff;border:0;border-radius:6px;font-size:1rem;font-weight:600;cursor:pointer}}button:disabled{{opacity:.6;cursor:wait}}button.sec{{background:#e2e8f0;color:var(--text)}}
.warn{{background:#fef3c7;border-left:4px solid #b45309;padding:10px 12px;border-radius:6px;font-size:.9rem;margin-bottom:14px}}.ok-box{{background:#dcfce7;border-left:4px solid #15803d;padding:10px 12px;border-radius:6px;font-size:.88rem;margin-bottom:10px}}
.status{{margin-top:12px;font-weight:600;color:#b91c1c}}details{{margin-top:14px;border:1px solid #cbd5e1;border-radius:8px;padding:10px 12px;background:#f1f5f9}}summary{{font-weight:700;color:var(--navy);cursor:pointer}}
.grid2{{display:grid;grid-template-columns:1fr 1fr;gap:10px}}footer{{margin-top:20px;padding-top:12px;border-top:1px solid #e2e8f0;font-size:.82rem;color:var(--muted);text-align:center}}</style></head>
<body><main class="card"><div style="display:flex;justify-content:flex-end;margin-bottom:8px"><select id="lang-sel" name="lang" form="wiz-form" aria-label="Language" style="width:auto;padding:4px 8px;font-size:.85rem"><option value="en-US" {"selected" if lang_v == "en-US" else ""}>English (US)</option><option value="pt-BR" {"selected" if lang_v == "pt-BR" else ""}>Portugues (BR)</option><option value="es-MX" {"selected" if lang_v == "es-MX" else ""}>Espanol (MX)</option></select>
</div>
<h1 id="ui-title">AI Job Radar — Guided Setup</h1><div class="warn" role="note"><span id="ui-warn">Privacy by Design: Use a PRIVATE repository. Emails, phones, IDs, addresses, and personal links are automatically stripped.</span></div>
<div class="prog-meta"><span id="step-label">Step 1 of 3</span><span id="pct-label">33% completed</span></div>
<div class="prog-wrap" role="progressbar" id="pbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="33" aria-valuetext="Step 1 of 3, 33 percent completed"><div class="prog-bar" id="pfill"></div></div>
<div id="live-msg" class="status" role="alert" aria-live="polite"></div>
<form method="POST" action="/" enctype="multipart/form-data" id="wiz-form">
<fieldset id="step-1"><legend id="leg-1" tabindex="-1">1. Professional Profile</legend>{cv_badge}
<label for="cv_file" id="lbl-cv">{"Resume PDF (optional — already loaded)" if has_cv else "Resume PDF (required)"}</label><span class="hint" id="h-cv">e.g., PDF exported from LinkedIn.</span>
<input type="file" id="cv_file" name="cv_file" accept=".pdf" aria-describedby="h-cv" {"" if has_cv else "required"}>
<label for="growth_file" id="lbl-gr">Growth / Achievements file (optional)</label><span class="hint" id="h-gr">Accepts .pdf, .md, or .txt with recent metrics.</span>
<input type="file" id="growth_file" name="growth_file" accept=".pdf,.md,.txt" aria-describedby="h-gr">
<details style="margin-top:14px"><summary>Optional Boost: Export LinkedIn Connections (Connections.csv)</summary>
<p style="font-size:.88rem;margin:8px 0">Uploading your LinkedIn <code>Connections.csv</code> enables <b>Referral Alerts</b> and adds those companies to the search engine. <i>Privacy: names and emails are discarded locally; only company counts are kept.</i></p>
<ol style="font-size:.88rem;padding-left:20px;margin:4px 0"><li>Go to LinkedIn &rarr; <b>Me</b> &rarr; <b>Settings &amp; Privacy</b> &rarr; <b>Data privacy</b> &rarr; <b>Get a copy of your data</b>.</li><li>Select <b>Connections</b> and click <b>Request archive</b> (~10 min).</li><li>Upload <code>Connections.csv</code> below.</li></ol></details>
<label for="connections_file">LinkedIn Connections CSV (optional)</label><input type="file" id="connections_file" name="connections_file" accept=".csv">
<details style="margin-top:14px"><summary>Instant Tool: Generate ATS-Optimized Resume Draft Only (No Job Search/Audit)</summary>
<p style="font-size:.88rem;margin:8px 0">Generates <code>optimized_resume_suggestion.md</code> by merging your Resume PDF and Growth file via Gemini without running the job monitor or weekly audit.</p>
<label for="quick_gemini_key">Gemini API Key</label>
<span class="hint">Get a free key at <a href="https://{ai_url}" target="_blank" rel="noopener">{ai_url}</a> &rarr; click <b>Create API key</b>.</span>
<input id="quick_gemini_key" type="password" placeholder="Paste AIza...">
<div style="margin-top:10px"><button type="button" class="sec" id="btn-opt-only">Generate ATS Resume Now</button></div>
<div id="opt-preview-box" hidden style="margin-top:12px">
  <label for="opt-preview-text">Generated ATS-Optimized Resume Preview</label>
  <textarea id="opt-preview-text" rows="12" readonly style="width:100%;padding:10px;margin-top:6px;border:1px solid #94a3b8;border-radius:6px;font-family:ui-monospace,monospace;font-size:.85rem;background:#fff"></textarea>
  <div style="display:flex;gap:10px;margin-top:8px;flex-wrap:wrap">
    <button type="button" id="btn-adopt">Use This Optimized Resume as My Active Profile</button>
    <button type="button" class="sec" id="btn-copy">Copy Markdown</button>
  </div>
</div>
</details>
<div class="nav"><span></span><button type="button" id="btn-n2">Next: Target & Schedule &rarr;</button></div></fieldset>
<fieldset id="step-2" hidden><legend id="leg-2" tabindex="-1">2. Career Track, Roles, Region & Schedule</legend>
<label for="career_preset" id="lbl-preset">Career track preset</label>
<select id="career_preset" name="career_preset"><option value="auto_resume" {"selected" if preset_v == "auto_resume" else ""}>Auto-Detected from Resume (Recommended)</option><option value="support_sre" {"selected" if preset_v == "support_sre" else ""}>Tech Support / SRE / Escalation</option><option value="software_eng" {"selected" if preset_v == "software_eng" else ""}>Software Engineering / DevOps</option><option value="cybersecurity" {"selected" if preset_v == "cybersecurity" else ""}>Cybersecurity / Cloud Security / SecOps</option><option value="general_remote" {"selected" if preset_v == "general_remote" else ""}>General Remote Tech / Product</option></select>
<label for="titles" id="lbl-roles">Target roles (comma-separated)</label><input id="titles" name="titles" value="{titles_v}" placeholder="e.g., Senior Support Engineer, Software Engineer" required>
<label for="geo" id="lbl-geo">Preferred remote region</label><span class="hint" id="h-geo">e.g., Worldwide, Global, Americas, US, Europe.</span><input id="geo" name="geo" value="{geo_v}" aria-describedby="h-geo" required>
<label for="freq" id="lbl-freq">Search schedule</label>
<select id="freq" name="freq"><option value="1x" {"selected" if freq_v == "1x" else ""}>1x daily (09:00)</option><option value="2x" {"selected" if freq_v == "2x" else ""}>2x daily (09:00 & 19:00)</option><option value="weekly" {"selected" if freq_v == "weekly" else ""}>Weekly (Mondays 09:00)</option></select>
<div class="grid2">
<div><label for="min_usd">Min Salary USD/mo (0 = any)</label><input id="min_usd" name="min_usd" type="number" min="0" value="{int(prof.get("min_salary_usd", 0))}"></div>
<div><label for="min_brl">Min Salary BRL/mo (0 = any)</label><input id="min_brl" name="min_brl" type="number" min="0" value="{int(prof.get("min_salary_brl", 0))}"></div>
<div><label for="min_fit">Min ATS Fit % (default 40)</label><input id="min_fit" name="min_fit" type="number" min="10" max="95" value="{int(prof.get("min_fit_percent", 40))}"></div>
<div><label for="max_age">Max Job Age (days)</label><input id="max_age" name="max_age" type="number" min="1" max="90" value="{int(prof.get("max_job_age_days", 30))}"></div>
</div>
<label for="utc_offset" id="lbl-utc">Your Local Timezone (UTC)</label>
<select id="utc_offset" name="utc_offset"><option value="-8" {"selected" if utc_v == -8 else ""}>UTC-8 (PST — US Pacific)</option><option value="-6" {"selected" if utc_v == -6 else ""}>UTC-6 (CST — Mexico City / Central)</option><option value="-5" {"selected" if utc_v == -5 else ""}>UTC-5 (EST — US Eastern / Bogota / Lima)</option><option value="-4" {"selected" if utc_v == -4 else ""}>UTC-4 (VET / CLT — Santiago / Manaus)</option><option value="-3" {"selected" if utc_v == -3 else ""}>UTC-3 (BRT — Brasilia / Buenos Aires)</option><option value="0" {"selected" if utc_v == 0 else ""}>UTC+0 (GMT / London / Lisbon)</option><option value="1" {"selected" if utc_v == 1 else ""}>UTC+1 (CET — Berlin / Madrid / Paris)</option><option value="2" {"selected" if utc_v == 2 else ""}>UTC+2 (EET — Bucharest / Cairo)</option><option value="5" {"selected" if utc_v == 5 else ""}>UTC+5:30 (IST — India)</option><option value="9" {"selected" if utc_v == 9 else ""}>UTC+9 (JST — Tokyo)</option></select>
<div class="grid2"><div><label for="start_hour" id="lbl-ws">Earliest Shift Start</label><select id="start_hour" name="start_hour">{hrs_s}</select></div><div><label for="end_hour" id="lbl-we">Latest Shift End</label><select id="end_hour" name="end_hour">{hrs_e}</select></div></div>
<span class="hint" id="h-win">Availability boundaries (not shift length): e.g., willing to start from 06:00 and wrap up by 22:00.</span>
<label><input type="checkbox" name="senior_only" value="1" {"checked" if prof.get("senior_only", True) else ""} style="width:auto;margin-right:8px">Exclude Junior / Intern / Entry-Level roles</label>
<div class="nav"><button type="button" class="sec" id="btn-p1">&larr; Back</button><button type="button" id="btn-n3">Next: Notifications &rarr;</button></div></fieldset>
<fieldset id="step-3" hidden><legend id="leg-3" tabindex="-1">3. Notification Channel & AI Audit</legend>
<label for="channel" id="lbl-chan">Notification channel</label>
<select id="channel" name="channel"><option value="telegram" {"selected" if ch_v == "telegram" else ""}>Telegram (Recommended — @BotFather + @userinfobot)</option><option value="email" {"selected" if ch_v == "email" else ""}>Email (Gmail via App Password)</option></select>
<details><summary id="ui-help">Help: How to get Telegram Token, Chat ID, Gmail App Password, or Gemini Key</summary><ol style="margin:8px 0 0;padding-left:20px;font-size:.9rem"><li><b>Telegram Token:</b> Search <code>@BotFather</code> on Telegram, send <code>/newbot</code>, and copy the token.</li><li><b>Telegram Chat ID:</b> Search <code>@userinfobot</code>, send <code>/start</code>, and copy your numeric <code>Id</code> (click <b>Start</b> on your new bot).</li><li><b>Gmail:</b> Google Account &rarr; <b>Security</b> &rarr; enable <b>2-Step Verification</b> &rarr; search <b>App passwords</b> and generate a 16-char code.</li><li><b>Gemini API (Required):</b> Visit <a href="https://{ai_url}" target="_blank" rel="noopener">{ai_url}</a> to enable Weekly AI Role Discovery &amp; Audit.</li></ol></details>
<label for="cred_id" id="lbl-id">{"Gmail Address" if ch_v == "email" else "Telegram Token (@BotFather)"}</label><input id="cred_id" name="cred_id" type="{"email" if ch_v == "email" else "password"}" required>
<label for="cred_secret" id="lbl-sec">{"Gmail App Password (16 chars)" if ch_v == "email" else "Telegram Chat ID (@userinfobot)"}</label><input id="cred_secret" name="cred_secret" type="{"password" if ch_v == "email" else "text"}" required>
<label for="gemini_key" id="lbl-gem">Gemini API Key (Required — powers Weekly AI Role Discovery &amp; Audit)</label>
<span class="hint" id="h-gem">Powers automated weekly discovery of compatible roles and ATS boards via Gemini. {"[Already configured]" if gem_active else ""}</span>
<input id="gemini_key" name="gemini_key" type="password" placeholder="Paste AIza..." {"" if gem_active else "required"}>
<label><input type="checkbox" name="run_now" value="1" checked style="width:auto;margin-right:8px"><span id="lbl-run">Trigger immediate cloud run after saving</span></label>
<label><input type="checkbox" name="optimize_resume" value="1" style="width:auto;margin-right:8px">Generate ATS-Optimized Resume Draft (merges Resume + Growth via Gemini into <code>optimized_resume_suggestion.md</code>)</label>
<div class="nav"><button type="button" class="sec" id="btn-p2">&larr; Back</button><button type="submit" id="btn-save">Save & Test</button></div></fieldset>
</form><footer><span id="ui-credits">Built by Alexandre Pezzini &bull; Free to share and adapt with attribution</span> (<a href="{cc_url}" target="_blank" rel="noopener">CC BY 4.0</a>)</footer></main>{js_ready}</body></html>"""  # noqa: S608  # nosec B608


def _upload_payload(part: MIMEPart) -> bytes:
    # With decode=True, the email API returns bytes for leaf parts and None for multipart parts.
    return cast(bytes | None, part.get_payload(decode=True)) or b""


class SetupHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # The default request and parsing-error logs can include the bootstrap URL.
        pass

    def end_headers(self):
        nonce = getattr(self, "page_nonce", None)
        inline_source = f"'nonce-{nonce}'" if nonce else "'none'"
        self.send_header(
            "Content-Security-Policy",
            (
                f"default-src 'none'; script-src {inline_source}; style-src {inline_source}; "
                "style-src-attr 'unsafe-inline'; connect-src 'self'; base-uri 'none'; "
                "form-action 'none'; frame-ancestors 'none'"
            ),
        )
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def _deny(self, *, as_json=False):
        # Choose public UI copy without reading the saved profile.
        languages = {locale.split("-")[0]: locale for locale in SETUP_STRINGS}
        locale = next(
            (
                languages[tag]
                for tag in (
                    entry.partition(";")[0].strip().lower().partition("-")[0]
                    for entry in self.headers.get("Accept-Language", "").split(",")
                )
                if tag in languages
            ),
            "en-US",
        )
        message = _setup_strings(locale)["setup_open_terminal_link"]
        self.send_response(403)
        self.send_header("Content-Language", locale)
        if as_json:
            self.send_header("Content-Type", "application/json")
            body = json.dumps({"error": message})
        else:
            self.send_header("Content-Type", "text/html; charset=utf-8")
            text = html.escape(message)
            body = (
                f'<!doctype html><html lang="{locale}"><meta charset="utf-8">'
                f"<title>{text}</title><main><h1>{text}</h1></main></html>"
            )
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        if not _host_ok(self):
            self._deny()
            return
        path, _, query = self.path.partition("?")
        if path != "/":
            self.send_error(404)
            return
        tokens = parse_qs(query, keep_blank_values=True).get("token", [])
        setup_token = cast(SetupServer, self.server).setup_token
        if len(tokens) != 1 or not _token_matches(tokens[0], setup_token):
            self._deny()
            return
        self.page_nonce = secrets.token_urlsafe(24)
        body = render_html(setup_token, self.page_nonce).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_error(405)

    def do_POST(self):
        if not _authorized(self):
            self._deny(as_json=True)
            return
        if self.path not in ("/", "/preview-roles", "/optimize-resume-only", "/apply-optimized-resume"):
            self.send_error(404)
            return
        try:
            content_len = int(self.headers.get("Content-Length", 0))
        except ValueError:
            content_len = -1
        if content_len < 0:
            self.send_error(400)
            return
        if content_len > 16 * 1024 * 1024:
            self.send_response(413)
            self.end_headers()
            self.wfile.write(b"Payload Too Large (max 16MB).")
            return
        raw_b = self.rfile.read(content_len)
        content_type = self.headers.get("Content-Type", "application/octet-stream")
        msg = BytesParser(policy=policy.default).parsebytes(
            b"Content-Type: " + content_type.encode() + b"\r\n\r\n" + raw_b
        )

        if self.path == "/preview-roles":
            try:
                p_files = {
                    p.get_param("name", header="content-disposition"): (filename, _upload_payload(p))
                    for p in msg.iter_parts()
                    if (filename := p.get_filename())
                }
                full_txt = ""
                if "cv_file" in p_files and p_files["cv_file"][0]:
                    full_txt = validate_and_extract_upload(*p_files["cv_file"][::-1])
                    if "growth_file" in p_files and p_files["growth_file"][0]:
                        full_txt += "\n\n## Growth\n" + validate_and_extract_upload(*p_files["growth_file"][::-1])
                    with open("sanitized_resume.md", "w", encoding="utf-8") as f:
                        f.write("# Sanitized Professional Profile\n\n" + full_txt + "\n")
                elif os.path.exists("sanitized_resume.md"):
                    full_txt = open("sanitized_resume.md", encoding="utf-8").read()
                conns = {}
                if "connections_file" in p_files and p_files["connections_file"][0]:
                    conns = parse_linkedin_connections_csv(*p_files["connections_file"][::-1])
                    with open(".preview_connections.json", "w", encoding="utf-8") as f:
                        json.dump(conns, f)
                roles = extract_recent_roles(full_txt)
                summary = f"Loaded {len(roles)} suggested roles & {len(conns)} LinkedIn companies (PII stripped)."
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"roles": roles, "summary": summary}).encode())
                return
            except ValueError as err:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(err)}).encode())
                return

        # Local setup uses the operator's Git from PATH with fixed arguments and no shell.
        if self.path == "/optimize-resume-only":
            try:
                p_fields, p_files = {}, {}
                for part in msg.iter_parts():
                    nm, fn = part.get_param("name", header="content-disposition"), part.get_filename()
                    if fn:
                        p_files[nm] = (fn, _upload_payload(part))
                    else:
                        p_fields[nm] = part.get_content().strip()
                if "cv_file" in p_files and p_files["cv_file"][0]:
                    full_txt = validate_and_extract_upload(*p_files["cv_file"][::-1])
                    if "growth_file" in p_files and p_files["growth_file"][0]:
                        full_txt += "\n\n## Growth\n" + validate_and_extract_upload(*p_files["growth_file"][::-1])
                    with open("sanitized_resume.md", "w", encoding="utf-8") as f:
                        f.write("# Sanitized Professional Profile\n\n" + full_txt + "\n")
                ok_opt, detail_opt, content_opt = generate_ats_resume_suggestion(p_fields.get("gemini_key", ""))
                if (
                    ok_opt
                    and verify_private_repo_guard()
                    and "alexandrepezzini/ai-job-radar-template" not in open(".git/config", encoding="utf-8").read()
                ):
                    subprocess.run(
                        ["git", "add", "sanitized_resume.md", "optimized_resume_suggestion.md"],  # noqa: S607
                        check=False,
                    )
                    subprocess.run(
                        ["git", "commit", "-m", "docs: generate ATS-optimized resume draft"],  # noqa: S607
                        check=False,
                    )
                    subprocess.run(["git", "push"], check=False)  # noqa: S607
                self.send_response(200 if ok_opt else 400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"message": detail_opt, "content": content_opt}).encode())
                return
            except ValueError as err:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(err)}).encode())
                return

        if self.path == "/apply-optimized-resume":
            if not os.path.exists("optimized_resume_suggestion.md"):
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"message": "No optimized resume found to apply."}).encode())
                return
            with open("optimized_resume_suggestion.md", encoding="utf-8") as f:
                opt_raw = f.read()
            safe_opt = validate_and_extract_upload(opt_raw.encode("utf-8"), "optimized_resume_suggestion.md")
            with open("sanitized_resume.md", "w", encoding="utf-8") as f:
                f.write(safe_opt + "\n")
            if (
                verify_private_repo_guard()
                and "alexandrepezzini/ai-job-radar-template" not in open(".git/config", encoding="utf-8").read()
            ):
                subprocess.run(
                    ["git", "add", "sanitized_resume.md", "optimized_resume_suggestion.md"],  # noqa: S607
                    check=False,
                )
                subprocess.run(
                    ["git", "commit", "-m", "chore: adopt ATS-optimized resume as active profile"],  # noqa: S607
                    check=False,
                )
                subprocess.run(["git", "push"], check=False)  # noqa: S607
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {"message": "Active profile (sanitized_resume.md) replaced with your ATS-optimized resume!"}
                ).encode()
            )
            return

        if not verify_private_repo_guard():
            self.send_response(403)
            self.end_headers()
            self.wfile.write(b"BLOCKED: Public repository detected. Switch to PRIVATE.")
            return

        fields, files = {}, {}
        for part in msg.iter_parts():
            name, fname = part.get_param("name", header="content-disposition"), part.get_filename()
            if fname:
                files[name] = (fname, _upload_payload(part))
            else:
                fields[name] = part.get_content().strip()

        prev = json.load(open("user_profile.json", encoding="utf-8")) if os.path.exists("user_profile.json") else {}
        net_conns = dict(prev.get("network_connections") or {})
        if os.path.exists(".preview_connections.json"):
            with open(".preview_connections.json", encoding="utf-8") as f:
                net_conns = json.load(f)
            os.remove(".preview_connections.json")
        if "connections_file" in files and files["connections_file"][0]:
            net_conns = parse_linkedin_connections_csv(*files["connections_file"][::-1])

        if "cv_file" in files and files["cv_file"][0]:
            full = validate_and_extract_upload(*files["cv_file"][::-1])
            if "growth_file" in files and files["growth_file"][0]:
                full += "\n\n## Growth\n" + validate_and_extract_upload(*files["growth_file"][::-1])
            with open("sanitized_resume.md", "w", encoding="utf-8") as f:
                f.write("# Sanitized Professional Profile\n\n" + full + "\n")
        else:
            full = open("sanitized_resume.md", encoding="utf-8").read() if os.path.exists("sanitized_resume.md") else ""

        titles = [x.strip().lower() for x in fields.get("titles", "").split(",") if x.strip()]
        geo, freq = fields.get("geo", "Worldwide"), fields.get("freq", "1x")
        preset, ch = fields.get("career_preset", "auto_resume"), fields.get("channel", "telegram")
        cid, csec, gkey = fields.get("cred_id", ""), fields.get("cred_secret", ""), fields.get("gemini_key", "")
        start_h, end_h = int(fields.get("start_hour") or 6), int(fields.get("end_hour") or 22)

        update_schedule_cron(freq)
        toggle_audit_schedule(True)
        ok_msg = test_email(cid, csec.replace(" ", "")) if ch == "email" else test_telegram(cid, csec)
        sec = (
            {"GMAIL_USER": cid, "GMAIL_APP_PASSWORD": csec.replace(" ", "")}
            if ch == "email"
            else {"TELEGRAM_TOKEN": cid, "TELEGRAM_CHAT_ID": csec}
        )
        if gkey:
            sec["GEMINI_API_KEY"] = gkey

        profile_payload = {
            "career_preset": preset,
            "notification_channel": ch,
            "target_titles": titles,
            "target_region": geo,
            "frequency": freq,
            "min_salary_usd": int(fields.get("min_usd") or 0),
            "min_salary_brl": int(fields.get("min_brl") or 0),
            "min_fit_percent": int(fields.get("min_fit") or 40),
            "max_job_age_days": int(fields.get("max_age") or 30),
            "utc_offset": int(fields.get("utc_offset") or -5),
            "start_hour": start_h,
            "end_hour": end_h,
            "senior_only": bool(fields.get("senior_only")),
            "gemini_enabled": True,
            "experience_years": infer_experience_and_skills(full),
            "network_connections": net_conns,
            "language": fields.get("lang", "en-US"),
        }
        with open("user_profile.json", "w", encoding="utf-8") as f:
            json.dump(profile_payload, f, indent=2)

        wfs = ["job_monitor.yml", "weekly_audit.yml"] if fields.get("run_now") else []
        opt_msg = ""
        if fields.get("optimize_resume"):
            ok_opt, detail_opt, _ = generate_ats_resume_suggestion(gkey or os.environ.get("GEMINI_API_KEY", ""))
            opt_msg = detail_opt

        if (
            verify_private_repo_guard()
            and "alexandrepezzini/ai-job-radar-template" not in open(".git/config", encoding="utf-8").read()
        ):
            files_to_add = [
                f
                for f in (
                    "sanitized_resume.md",
                    "user_profile.json",
                    "optimized_resume_suggestion.md",
                    ".github/workflows/job_monitor.yml",
                    ".github/workflows/weekly_audit.yml",
                )
                if os.path.exists(f)
            ]
            # Only the existing files from the hardcoded allowlist are passed to Git.
            subprocess.run(["git", "add"] + files_to_add, check=False)  # noqa: S603
            subprocess.run(
                ["git", "commit", "-m", "chore: configure sanitized profile and schedule"],  # noqa: S607
                check=False,
            )
            subprocess.run(["git", "push"], check=False)  # noqa: S607

        gh = push_secrets_and_trigger(sec, wfs)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        msg_sec = (
            f"Secrets saved! Workflows triggered: {html.escape(', '.join(gh['triggered']) or 'None')}"
            if gh["secrets_saved"]
            else "Local/template mode: commit sanitized_resume.md and user_profile.json to your PRIVATE repo."
        )
        opt_html = f"<p><b>ATS Resume Draft:</b> {html.escape(opt_msg)}</p>" if opt_msg else ""
        self.wfile.write(
            f"<div style='font-family:system-ui;max-width:600px;margin:40px auto;padding:24px;border-radius:12px;border:2px solid #1b365d;background:#f8fafc'><h2>Configuration Saved!</h2><p><b>Notification test:</b> {'Success' if ok_msg else 'Failed'}</p><p><b>Weekly AI Audit:</b> Enabled (Gemini configured)</p>{opt_html}<p><b>GitHub Status:</b> {html.escape(msg_sec)}</p></div>".encode()
        )


if __name__ == "__main__":
    with SetupServer(("127.0.0.1", 8765)) as server:
        url = f"http://127.0.0.1:{server.server_port}/?token={server.setup_token}"
        print(f"Web setup server running at {url} (Press Ctrl+C to stop)", flush=True)
        webbrowser.open(url)
        server.serve_forever()
