import os
import json
import html
import webbrowser
import hmac
import secrets
# The role preview uses a fixed Python worker command with isolated environment and a timeout.
import subprocess  # nosec B404
import sys
from pathlib import Path
from email import policy
from email.message import MIMEPart
from email.parser import BytesParser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from threading import Lock
import logging
from typing import cast
from urllib.parse import parse_qs
from i18n import STRINGS, WIZARD_SECURITY_STRINGS as SETUP_STRINGS
from core_setup import (
    RESUME_MAX_CHARS,
    validate_and_extract_upload,
    extract_recent_roles,
    infer_experience_and_skills,
    parse_utc_offset,
    schedule_label,
    SCHEDULE_CRONS,
    WIZARD_UTC_OFFSETS,
    WIZARD_DEFAULT_OFFSETS,
    utc_offset_label,
    parse_linkedin_connections_csv,
    get_private_publication_target,
    read_saved_resume,
    sanitize_pii,
    validate_saved_resume,
    verify_private_repo_guard,
    update_schedule_cron,
    toggle_audit_schedule,
    push_secrets_and_trigger,
)
from setup_wizard import GEMINI_SETUP_STRINGS, test_telegram, test_email
from resume_optimizer import (
    GEMINI_OPT_IN_FIELD, extract_resume_section, generate_ats_resume_suggestion,
    optimizer_strings, profile_has_gemini_consent, write_resume_text,
)
from provisioning_strings import PROVISIONING_STRINGS, provisioning_messages
from wizard_i18n import HTML_LANG, LOCALE_OPTIONS, WIZARD_UI_STRINGS


def _setup_strings(locale):
    return {**SETUP_STRINGS[locale], **STRINGS[locale], **PROVISIONING_STRINGS[locale], **GEMINI_SETUP_STRINGS[locale]}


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


class SetupServer(ThreadingHTTPServer):
    def __init__(self, server_address):
        self.setup_token = secrets.token_urlsafe(32)
        self.optimized_preview = ""
        self.preview_generation = 0
        self.mutation_lock = Lock()
        self.role_search_lock = Lock()
        self.publication_target: tuple[str, str, str] | None = None
        super().__init__(server_address, SetupHandler)

    def handle_error(self, request, client_address):
        # socketserver's default traceback can include credentials or upload data.
        logging.getLogger(__name__).warning("Setup connection failed")


JS_BLOCK = r"""<script nonce="__NONCE__">
const SETUP_TOKEN=__SETUP_TOKEN__;
let HAS_CV=__HAS_CV__;
const HAS_PROF=__HAS_PROF__;
const I18N=__I18N__;
const SCHEDULE_LABELS=__SCHEDULE_LABELS__;
const byId=id=>document.getElementById(id);
const langSelect=byId('lang-sel');
const form=byId('wiz-form');
const statusBox=byId('live-msg');
const errorBox=byId('error-msg');
let CUR_STEP=1;
let operation=null;
let currentError=null;
let currentStatus=null;
const t=key=>I18N[langSelect.value][key];
function format(key, values){
  return t(key).replace(/\{(\w+)\}/g, (_, name)=>values[name]);
}
function setupPost(path,body){
  const options={method:'POST',headers:{'X-Setup-Token':SETUP_TOKEN},body,mode:'same-origin',redirect:'error'};
  options.headers['Accept-Language']=langSelect.value;
  options.headers.Accept='application/json';
  return fetch(path,options);
}
async function responseData(res){
  return (res.headers.get('Content-Type')||'').includes('application/json') ? await res.json() : {};
}
function clearError(){
  const field=currentError?.field;
  if(field){
    const ids=(field.getAttribute('aria-describedby')||'').split(/\s+/).filter(id=>id&&id!==errorBox.id);
    if(ids.length)field.setAttribute('aria-describedby',ids.join(' '));
    else field.removeAttribute('aria-describedby');
    field.removeAttribute('aria-invalid');
  }
  currentError=null;
  errorBox.textContent='';
}
function renderError(){
  if(!currentError)return;
  const {key, args, text, field}=currentError;
  const message=text||format(key,args);
  errorBox.textContent=field ? format('label_error',{field:field.labels[0].textContent,error:message}) : message;
}
function announce(key, text=''){
  clearError();
  currentStatus=key ? {key,text} : null;
  statusBox.textContent=currentStatus ? text||t(key) : '';
}
function showError(key, {text='', field=null, args={}}={}){
  announce(null);
  currentError={key,text,field,args};
  if(field){
    const step=Number(field.closest('fieldset').id.split('-')[1]);
    if(step!==CUR_STEP)showStep(step,false);
    const details=field.closest('details');
    if(details)details.open=true;
    const hints=field.getAttribute('aria-describedby');
    field.setAttribute('aria-describedby',hints ? hints+' '+errorBox.id : errorBox.id);
    field.setAttribute('aria-invalid','true');
  }
  renderError();
  if(field)field.focus();
}
function validate(fields){
  for(const field of fields){
    if(!field.willValidate)continue;
    const v=field.validity;
    if(v.badInput||v.stepMismatch){showError('number_invalid',{field});return false;}
    if(v.valueMissing||(field.required&&field.type==='text'&&!field.value.trim())){
      showError(field.id==='cv_file'?'resume_required':'required',{field});return false;
    }
    if(v.typeMismatch){showError('email_invalid',{field});return false;}
    if(v.rangeUnderflow){showError('number_min',{field,args:{min:field.min}});return false;}
    if(v.rangeOverflow){showError('number_max',{field,args:{max:field.max}});return false;}
    if(!v.valid){showError('field_invalid',{field});return false;}
  }
  return true;
}
function startOperation(button,label){
  operation={button,label};
  button.disabled=true;
  button.setAttribute('aria-busy','true');
  button.textContent=t(label);
  announce(label);
}
function endOperation(){
  const {button}=operation;
  operation=null;
  button.removeAttribute('aria-busy');
  button.textContent=t(button.dataset.i18n);
  button.disabled=false;
}
function uploadFiles(ids){
  const fd=new FormData();
  for(const id of ids){
    const file=byId(id).files[0];
    if(file)fd.append(id,file);
  }
  return fd;
}
async function runOptimizeOnly(){
  if(operation)return;
  const cv=byId('cv_file');
  const consent=byId('preview_gemini_opt_in');
  const key=byId('quick_gemini_key');
  if(!HAS_CV&&!cv.files.length){showError('resume_required',{field:cv});return;}
  if(!consent.checked){showError('allow_preview',{field:consent});return;}
  if(!key.value.trim()){showError('key_required',{field:key});return;}
  byId('opt-preview-text').value='';
  byId('opt-preview-box').hidden=true;
  startOperation(byId('btn-opt-only'),'generating');
  try{
    const fd=uploadFiles(['cv_file','growth_file']);
    fd.append('gemini_key',key.value.trim());
    fd.append('gemini_opt_in','1');
    consent.checked=false;
    fd.append('progress_stream','1');
    const res=await setupPost('/optimize-resume-only',fd);
    let data;
    if(res.headers.get('Content-Type')?.includes('application/x-ndjson')&&res.body){
      const reader=res.body.getReader(), decoder=new TextDecoder();
      let pending='';
      while(true){
        const {done,value}=await reader.read();
        pending+=decoder.decode(value,{stream:!done});
        const lines=pending.split('\n');
        pending=lines.pop();
        for(const line of lines){
          const event=JSON.parse(line);
          if(['gemini_retrying','gemini_fallback','gemini_model_not_found'].includes(event.progress)){
            announce(event.progress);
          }
          else if(typeof event.ok==='boolean')data=event;
        }
        if(done)break;
      }
      if(!data)throw new Error('Missing generation result');
    }else{
      data=await responseData(res);
    }
    if(!res.ok||data.ok===false){showError('request_failed',{text:data.error||data.message});return;}
    if(typeof data.content==='string'&&data.content){
      byId('opt-preview-text').value=data.content;
      byId('btn-adopt').hidden=false;
      byId('opt-preview-box').hidden=false;
      const optimizeOnSave=byId('optimize_resume');
      optimizeOnSave.checked=false;
      optimizeOnSave.disabled=true;
      byId('optimize-on-save-option').hidden=true;
    }
    announce('draft_ready',data.message);
  }catch{showError('request_failed');}
  finally{endOperation();}
}
async function adoptOptimizedResume(){
  if(operation)return;
  startOperation(byId('btn-adopt'),'applying');
  try{
    const res=await setupPost('/apply-optimized-resume');
    const data=await responseData(res);
    if(!res.ok){showError('request_failed',{text:data.error||data.message});return;}
    HAS_CV=true;
    for(const id of ['cv_file','growth_file'])byId(id).value='';
    byId('cv_file').required=false;
    setLang(langSelect.value);
    // The server consumes a preview after applying it; leave it available to copy only.
    byId('btn-adopt').hidden=true;
    byId('btn-copy').focus();
    announce('applied',data.message);
  }catch{showError('request_failed');}
  finally{endOperation();}
}
function setLang(locale){
  const d=I18N[locale];
  document.documentElement.lang=d.html_lang;
  document.title=d.document_title;
  for(const el of document.querySelectorAll('[data-i18n]'))el.textContent=d[el.dataset.i18n];
  for(const el of document.querySelectorAll('[data-placeholder]'))el.placeholder=d[el.dataset.placeholder];
  for(const el of document.querySelectorAll('[data-aria-label]'))el.setAttribute('aria-label',d[el.dataset.ariaLabel]);
  byId('lbl-cv').textContent=HAS_CV?d.cv_opt:d.cv;
  byId('prior-resume').hidden=!HAS_CV;
  const offset=byId('utc_offset');
  if(!HAS_PROF&&!offset.dataset.edited)offset.value=d.default_offset;
  toggleChannel();
  updateScheduleLabels(locale);
  updateProg(CUR_STEP);
  if(operation)operation.button.textContent=d[operation.label];
  if(currentStatus)statusBox.textContent=currentStatus.text||d[currentStatus.key];
  renderError();
}
function updateScheduleLabels(locale){
  const byFreq=SCHEDULE_LABELS[locale][byId('utc_offset').value];
  for(const opt of byId('freq').options)opt.textContent=byFreq[opt.value];
}
function updateProg(n){
  const pct=n===1?33:(n===2?66:100);
  byId('pfill').style.width=pct+'%';
  byId('step-label').textContent=format('step_tpl',{n});
  byId('pct-label').textContent=format('pct_tpl',{p:pct});
  byId('pbar').setAttribute('aria-valuenow',pct);
  byId('pbar').setAttribute('aria-valuetext',byId('step-label').textContent+', '+byId('pct-label').textContent);
}
let finalGeminiKeyEdited=false;
function carryGeminiKey(){
  if(finalGeminiKeyEdited)return;
  const key=byId('quick_gemini_key').value.trim();
  byId('gemini_key').value=key;
  byId('gemini-key-carried').hidden=!key;
}
function showStep(n,focusHeading=true){
  if(n===3)carryGeminiKey();
  if(n===2)updateLinkedInAlertLinks();
  CUR_STEP=n;
  for(const i of [1,2,3])byId('step-'+i).hidden=i!==n;
  updateProg(n);
  if(focusHeading)byId('leg-'+n).focus();
}
async function searchMoreRoles(){
  if(operation||!validate(byId('step-2').elements))return;
  const fd=uploadFiles(['cv_file','growth_file']);
  for(const id of ['titles','geo','career_preset','max_age','utc_offset','start_hour','end_hour','min_usd','min_brl']){
    fd.append(id,byId(id).value);
  }
  if(byId('senior_only').checked)fd.append('senior_only','1');
  const panel=byId('role-search-results'), list=byId('role-search-list');
  panel.hidden=true;
  panel.open=false;
  byId('role-search-confirmation').hidden=true;
  list.replaceChildren();
  startOperation(byId('btn-role-search'),'role_search_busy');
  try{
    const res=await setupPost('/discover-roles',fd);
    const data=await responseData(res);
    if(!res.ok){showError('role_search_error',{text:data.error});return;}
    for(const role of data.suggestions){
      const label=document.createElement('label'), box=document.createElement('input');
      // The title field is comma-separated; use the literal role prefix before any qualifiers.
      box.type='checkbox';box.value=role.title.split(',')[0].trim();
      label.className='check';
      const details=document.createElement('span');
      details.append([box.value, role.company, role.location, role.skills.join(', ')].join(' | '));
      if(role.gaps.length){
        const gaps=document.createElement('span');gaps.dataset.i18n='role_search_gaps';
        gaps.textContent=t('role_search_gaps');details.append(' | ',gaps,` ${role.gaps.join(', ')}`);
      }
      label.append(box,details);list.append(label);
    }
    byId('role-search-sources').textContent=data.sources.map(source=>`${source.name}: ${source.jobs}`).join(' | ');
    byId('role-search-partial').hidden=!data.sources.some(source=>source.status!=='complete');
    const hasSuggestions=list.childElementCount>0;
    byId('btn-role-select-all').hidden=!hasSuggestions;
    byId('btn-role-add').hidden=!hasSuggestions;
    panel.hidden=false;
    panel.open=true;
    announce(hasSuggestions?'role_search_ready':'role_search_empty');
  }catch{showError('role_search_error');}
  finally{endOperation();}
}
function selectAllRoles(){
  if(operation)return;
  for(const box of byId('role-search-list').querySelectorAll('input[type="checkbox"]')){
    box.checked=true;
  }
  announce('role_search_all_selected');
}
function addSelectedRoles(){
  if(operation)return;
  const selected=byId('role-search-list').querySelectorAll('input:checked');
  const confirmation=byId('role-search-confirmation');
  confirmation.hidden=true;
  if(!selected.length){announce('role_search_select_required');return;}
  const input=byId('titles'), titles=new Map();
  const cleanTitle=value=>value.trim().replace(/\s+/g,' ');
  for(const value of input.value.split(',')){
    const title=cleanTitle(value), key=title.toLowerCase();
    if(title&&!titles.has(key))titles.set(key,title);
  }
  const initialSize=titles.size;
  for(const box of selected){
    const title=cleanTitle(box.value), key=title.toLowerCase();
    if(title&&!titles.has(key))titles.set(key,title);
    box.checked=false;
  }
  if(titles.size===initialSize){announce('role_search_already_added');return;}
  input.value=Array.from(titles.values()).join(', ');
  updateLinkedInAlertLinks();
  byId('role-search-results').open=false;
  announce(null);
  confirmation.hidden=false;
  confirmation.focus();
}
function updateLinkedInAlertLinks(){
  const titles=new Map();
  for(const entry of byId('titles').value.split(',')){
    const title=entry.replace(/["“”„‟]/g,' ').trim().replace(/\s+/g,' ');
    if(title&&!titles.has(title.toLowerCase()))titles.set(title.toLowerCase(),title);
    if(titles.size===5)break;
  }
  const roles=Array.from(titles.values());
  const url=new URL('https://www.linkedin.com/jobs/search/');
  url.searchParams.set('keywords',roles.map(title=>'"'+title+'"').join(' OR '));
  const region=byId('geo').value.trim().replace(/\s+/g,' ');
  if(region)url.searchParams.set('location',region);
  url.searchParams.set('f_WT','2');
  for(const suffix of ['','-saved']){
    byId('linkedin-alert'+suffix).hidden=!roles.length;
    const list=byId('linkedin-alert-roles'+suffix);
    list.replaceChildren();
    for(const title of roles){
      const item=document.createElement('li');
      item.textContent=title;
      list.append(item);
    }
    const link=byId('linkedin-alert-link'+suffix);
    if(roles.length)link.href=url.href;
    else link.removeAttribute('href');
  }
}
async function goStep(n){
  if(operation)return;
  announce(null);
  if(n>CUR_STEP&&!validate(byId('step-'+CUR_STEP).elements))return;
  if(CUR_STEP===1&&n===2&&['cv_file','growth_file','connections_file'].some(id=>byId(id).files.length)){
    startOperation(byId('btn-n2'),'analyzing');
    try{
      const res=await setupPost('/preview-roles',uploadFiles(['cv_file','growth_file','connections_file']));
      const data=await responseData(res);
      if(!res.ok){showError('upload_failed',{text:data.error});return;}
      if(!byId('titles').value.trim()&&Array.isArray(data.roles))byId('titles').value=data.roles.join(', ');
      announce('processed',data.summary);
    }catch{showError('upload_failed');return;}
    finally{endOperation();}
  }
  showStep(n);
}
function toggleChannel(){
  const em=byId('channel').value==='email';
  byId('lbl-id').textContent=t(em?'gmail_address':'telegram_token');
  byId('lbl-sec').textContent=t(em?'gmail_password':'telegram_chat');
  byId('cred_id').type=em?'email':'password';
  byId('cred_secret').type=em?'password':'text';
  byId('cred_id').autocomplete=em?'username':'current-password';
  byId('cred_secret').autocomplete=em?'current-password':'off';
}
function resetPublication(){
  byId('publication-details').hidden=true;
  for(const id of ['publication_repo','publication_branch'])byId(id).value='';
  for(const id of ['publish_profile','run_now']){
    byId(id).checked=false;
    byId(id).disabled=true;
  }
}
function renderPublicationTarget(){
  byId('publication-destination').textContent=format('publication_destination',{
    repo:byId('publication_repo').value, branch:byId('publication_branch').value
  });
}
async function lookupPublicationTarget(){
  if(operation)return;
  resetPublication();
  const pat=byId('github_pat');
  const token=pat.value.trim();
  if(!token){showError('publication_token_required',{field:pat});return;}
  startOperation(byId('btn-publication-target'),'publication_checking');
  try{
    const fd=new FormData();
    fd.append('github_pat',token);
    fd.append('lang',langSelect.value);
    const res=await setupPost('/publication-target',fd);
    const data=await responseData(res);
    if(pat.value.trim()!==token){announce(null);return;}
    if(!res.ok){showError('publication_unverified',{text:data.error,field:pat});return;}
    byId('publication_repo').value=data.repo;
    byId('publication_branch').value=data.branch;
    renderPublicationTarget();
    byId('publication-details').hidden=false;
    byId('publish_profile').disabled=false;
    byId('publish_profile').focus();
    announce(null);
  }catch{showError('publication_unverified',{field:pat});}
  finally{endOperation();}
}
async function onSaveSubmit(event){
  event.preventDefault();
  if(operation)return;
  if(CUR_STEP<3){await goStep(CUR_STEP+1);return;}
  if(!validate(form.elements))return;
  const button=byId('btn-save');
  startOperation(button,'saving');
  try{
    const formData=new FormData(form);
    if(!byId('gemini_opt_in').checked)formData.delete('gemini_key');
    byId('github_pat').value='';
    resetPublication();
    const res=await setupPost('/',formData);
    const data=await responseData(res);
    if(!res.ok){showError('setup_save_failed',{text:data.error});return;}
    if(!data.details&&(res.headers.get('Content-Type')||'').includes('text/html')){
      // Legacy save replies are a well-formed fragment. Read only their text, never insert nodes.
      const summary=new DOMParser().parseFromString(await res.text(),'application/xml');
      data.details=Array.from(summary.querySelectorAll('div > p'),p=>p.textContent);
    }
    announce(null);
    for(const id of ['quick_gemini_key','gemini_key'])byId(id).value='';
    form.hidden=true;
    langSelect.disabled=true;
    byId('progress').hidden=true;
    const heading=byId('save-heading');
    heading.textContent=data.title||t('saved');
    // The JSON summary is presentation text, not markup.
    const details=Array.isArray(data.details) ? data.details : [data.message];
    for(const line of details){
      if(typeof line!=='string'||!line)continue;
      const paragraph=document.createElement('p');
      paragraph.textContent=line;
      byId('save-result').append(paragraph);
    }
    updateLinkedInAlertLinks();
    byId('save-result').hidden=false;
    heading.focus();
  }catch{showError('setup_save_failed');}
  finally{endOperation();}
}
langSelect.addEventListener('change',()=>{setLang(langSelect.value);renderPublicationTarget();});
byId('gemini_key').addEventListener('input',()=>{
  finalGeminiKeyEdited=true;
  byId('gemini-key-carried').hidden=true;
});
byId('github_pat').addEventListener('input',resetPublication);
byId('btn-role-search').addEventListener('click',searchMoreRoles);
byId('btn-role-select-all').addEventListener('click',selectAllRoles);
byId('btn-role-add').addEventListener('click',addSelectedRoles);
for(const id of ['titles','geo'])byId(id).addEventListener('input',updateLinkedInAlertLinks);
byId('btn-publication-target').addEventListener('click',lookupPublicationTarget);
byId('publish_profile').addEventListener('change',event=>{
  const run=byId('run_now');
  run.disabled=!event.currentTarget.checked;
  if(run.disabled)run.checked=false;
});
byId('utc_offset').addEventListener('change',event=>{
  event.currentTarget.dataset.edited='true';
  updateScheduleLabels(langSelect.value);
});
byId('channel').addEventListener('change',()=>{clearError();toggleChannel();});
for(const type of ['input','change'])form.addEventListener(type,event=>{
  if(event.target===currentError?.field)clearError();
});
byId('btn-opt-only').addEventListener('click',runOptimizeOnly);
byId('btn-adopt').addEventListener('click',adoptOptimizedResume);
byId('btn-copy').addEventListener('click',async()=>{
  if(operation)return;
  try{await navigator.clipboard.writeText(byId('opt-preview-text').value);announce('copied');}
  catch{showError('copy_failed');}
});
for(const [id,step] of [['btn-n2',2],['btn-p1',1],['btn-n3',3],['btn-p2',2]]){
  byId(id).addEventListener('click',()=>goStep(step));
}
form.addEventListener('submit',onSaveSubmit);
setLang(langSelect.value);
</script>"""


def _read_saved_profile() -> dict:
    if os.path.exists("user_profile.json"):
        with open("user_profile.json", encoding="utf-8") as f:
            try:
                profile = json.load(f)
            except (ValueError, RecursionError):
                return {}
        if isinstance(profile, dict):
            return profile
    return {}


def _read_profile_uploads(files: dict) -> str:
    if "cv_file" in files:
        text = "# Sanitized Professional Profile\n\n" + validate_and_extract_upload(
            *files["cv_file"], max_chars=RESUME_MAX_CHARS,
        )
    else:
        text = read_saved_resume("sanitized_resume.md")
    if "growth_file" in files:
        growth = validate_and_extract_upload(*files["growth_file"], max_chars=RESUME_MAX_CHARS, growth=True)
        text += "\n\n## Growth\n" + growth
    return text


def render_html(setup_token: str, nonce: str, detected_locale: str = "en-US") -> str:
    has_cv = os.path.exists("sanitized_resume.md")
    prof = _read_saved_profile()
    titles = prof.get("target_titles")
    titles_v = html.escape(", ".join(title for title in titles if isinstance(title, str))) if isinstance(titles, list) else ""
    geo = prof.get("target_region")
    geo_v = html.escape(geo if isinstance(geo, str) else "Worldwide")
    freq_v = prof.get("schedule") or prof.get("frequency") or "1x"
    preset_v = prof.get("career_preset", "auto_resume")
    ch_v = prof.get("notification_channel", "telegram")
    is_email = ch_v == "email"
    gem_active = profile_has_gemini_consent(prof)
    language = prof.get("language")
    locale = language if isinstance(language, str) and language in WIZARD_UI_STRINGS else detected_locale
    if locale not in WIZARD_UI_STRINGS:
        locale = "en-US"
    strings = WIZARD_UI_STRINGS[locale]
    default_offset = WIZARD_DEFAULT_OFFSETS[locale]
    try:
        utc_v = parse_utc_offset(prof.get("utc_offset", default_offset))
    except ValueError:
        utc_v = default_offset
    offsets = sorted(set((*WIZARD_UTC_OFFSETS, utc_v)))
    utc_options = "".join(
        f'<option value="{offset:g}" {"selected" if offset == utc_v else ""}>{utc_offset_label(offset)}</option>'
        for offset in offsets
    )
    schedule_labels = {
        lang: {f"{offset:g}": {freq: schedule_label(freq, offset, lang) for freq in SCHEDULE_CRONS}
               for offset in offsets}
        for lang in WIZARD_UI_STRINGS
    }
    freq_options = "".join(
        f'<option value="{freq}" {"selected" if freq == freq_v else ""}>{html.escape(label)}</option>'
        for freq, label in schedule_labels[locale][f"{utc_v:g}"].items()
    )
    localized = {
        lang: {
            **copy,
            "html_lang": HTML_LANG[lang],
            "default_offset": WIZARD_DEFAULT_OFFSETS[lang],
        }
        for lang, copy in WIZARD_UI_STRINGS.items()
    }

    def script_json(data: object) -> str:
        return json.dumps(data).replace("<", "\\u003c")

    nonce_attr = html.escape(nonce)
    js_ready = (
        JS_BLOCK.replace("__HAS_CV__", script_json(has_cv))
        .replace("__HAS_PROF__", script_json("utc_offset" in prof))
        .replace("__I18N__", script_json(localized))
        .replace("__SCHEDULE_LABELS__", script_json(schedule_labels))
        .replace("__NONCE__", nonce_attr)
        .replace("__SETUP_TOKEN__", script_json(setup_token))
    )

    def text(key: str) -> str:
        return html.escape(strings[key])

    def copy_attrs(key: str) -> str:
        return f'data-i18n="{key}">{text(key)}'

    def selected(value: object, current: object) -> str:
        return " selected" if value == current else ""

    def integer(key: str, default: int) -> int:
        try:
            return int(prof.get(key, default))
        except (ValueError, TypeError, OverflowError):
            return default

    lang_options = "".join(
        f'<option value="{lang}" lang="{HTML_LANG[lang]}"{selected(lang, locale)}>{html.escape(label)}</option>'
        for lang, label in LOCALE_OPTIONS.items()
    )
    preset_options = "".join(
        f'<option value="{value}"{selected(value, preset_v)} {copy_attrs(key)}</option>'
        for value, key in (("auto_resume", "p_auto"), ("support_sre", "p_sup"), ("software_eng", "p_swe"),
                           ("cybersecurity", "p_sec"), ("general_remote", "p_gen"))
    )
    chan_options = "".join(
        f'<option value="{value}"{selected(value, ch_v)} {copy_attrs(key)}</option>'
        for value, key in (("telegram", "c_tg"), ("email", "c_em"))
    )

    def hours(current: int) -> str:
        return "".join(f'<option value="{h}"{selected(h, current)}>{h:02d}:00</option>' for h in range(24))

    ai_url = "https://aistudio.google.com/api-keys"
    cc_url = "https://creativecommons.org/licenses/by/4.0/"
    step_text = html.escape(strings["step_tpl"].format(n=1))
    pct_text = html.escape(strings["pct_tpl"].format(p=33))

    # This renders HTML form controls and CSS, not SQL.
    return f"""<!doctype html><html lang="{HTML_LANG[locale]}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{text('document_title')}</title><style nonce="{nonce_attr}">
:root{{--navy:#1b365d;--bg:#f8fafc;--text:#0f172a;--muted:#475569;--border:#64748b}}body{{font-family:system-ui,sans-serif;max-width:660px;margin:24px auto;padding:16px;background:var(--bg);color:var(--text);line-height:1.5}}
.card{{background:#fff;padding:24px;border-radius:12px;box-shadow:0 2px 12px rgba(0,0,0,.08)}}.prog-wrap{{background:#e2e8f0;height:10px;border-radius:999px;overflow:hidden;margin:8px 0 4px}}
.prog-bar{{background:var(--navy);height:100%;width:33%}}.prog-meta{{display:flex;justify-content:space-between;font-size:.88rem;color:var(--muted);font-weight:600;margin-bottom:16px}}
fieldset{{min-width:0;border:0;padding:0;margin:0}}[hidden]{{display:none!important}}legend{{font-size:1.15rem;font-weight:700;color:var(--navy);margin-bottom:8px}}
label{{display:block;font-weight:600;margin-top:14px}}.hint{{display:block;font-size:.85rem;color:var(--muted);margin-top:2px}}
input,select,textarea{{width:100%;min-height:24px;padding:10px;margin-top:6px;border:2px solid var(--border);border-radius:6px;font-size:1rem;box-sizing:border-box;background:#fff}}
:focus-visible{{outline:3px solid #2563eb;outline-offset:2px}}[aria-invalid=true]{{border-color:#b91c1c}}
.nav{{display:flex;flex-wrap:wrap;justify-content:space-between;gap:12px;margin-top:22px}}
button,a.sec{{min-height:24px;min-width:24px;padding:11px 20px;background:var(--navy);color:#fff;border:0;border-radius:6px;font:600 1rem system-ui;cursor:pointer}}button:disabled{{opacity:.6;cursor:wait}}button.sec,a.sec{{background:#e2e8f0;color:var(--text)}}
button,a.sec{{box-sizing:border-box;max-inline-size:100%;overflow-wrap:anywhere;white-space:normal}}
a.sec{{display:inline-flex;align-items:center;box-sizing:border-box;text-decoration:none}}#linkedin-alert{{margin-top:10px}}
.linkedin-roles{{margin-block:2px 1em;padding-inline-start:1.5em;overflow-wrap:anywhere}}
.check{{display:flex;gap:8px;align-items:flex-start;min-height:24px;cursor:pointer}}.check input{{width:24px;height:24px;margin:0;flex:none}}
.check>span{{min-inline-size:0;overflow-wrap:anywhere}}
.warn{{background:#fef3c7;border-left:4px solid #b45309;padding:10px 12px;border-radius:6px;font-size:.9rem;margin-bottom:14px}}.ok-box{{background:#dcfce7;border-left:4px solid #15803d;padding:10px 12px;border-radius:6px;font-size:.88rem;margin-bottom:10px}}
.status{{font-weight:600;color:var(--navy)}}.error{{font-weight:600;color:#b91c1c}}.status:not(:empty),.error:not(:empty){{margin-bottom:12px}}
.role-confirmation{{margin:12px 0 0;padding:10px 12px;border:1px solid #376454;border-radius:8px;
background:#ecfdf5;color:#14532d;font-weight:600;overflow-wrap:anywhere}}
details{{margin-top:14px;border:1px solid #cbd5e1;border-radius:8px;padding:10px 12px;background:#f1f5f9}}summary{{min-height:24px;font-weight:700;color:var(--navy);cursor:pointer}}
.grid2{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}}
.grid2>div{{display:flex;flex-direction:column;min-width:0}}
.grid2 label{{flex:1;overflow-wrap:anywhere}}
@media (max-width:480px){{.grid2{{grid-template-columns:minmax(0,1fr)}}}}
footer{{margin-top:20px;padding-top:12px;border-top:1px solid #e2e8f0;font-size:.82rem;color:var(--muted);text-align:center}}
footer a{{display:inline-flex;min-width:24px;min-height:24px;align-items:center}}</style></head>
<body><main class="card"><div style="display:flex;justify-content:flex-end;margin-bottom:8px">
<select id="lang-sel" name="lang" form="wiz-form" aria-label="{text('language')}" data-aria-label="language" style="width:auto;padding:4px 8px;font-size:.85rem">{lang_options}</select></div>
<h1 id="ui-title" {copy_attrs('title')}</h1><div class="warn" role="note" id="ui-warn" {copy_attrs('profile_privacy')}</div>
<div id="progress"><div class="prog-meta"><span id="step-label">{step_text}</span><span id="pct-label">{pct_text}</span></div>
<div class="prog-wrap" role="progressbar" id="pbar" aria-label="{text('progress')}" data-aria-label="progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="33" aria-valuetext="{step_text}, {pct_text}"><div class="prog-bar" id="pfill"></div></div></div>
<div id="live-msg" class="status" role="status"></div><div id="error-msg" class="error" role="alert"></div>
<form method="POST" action="/" enctype="multipart/form-data" id="wiz-form" novalidate>
<fieldset id="step-1"><legend id="leg-1" tabindex="-1" {copy_attrs('s1')}</legend>
<div id="prior-resume" class="ok-box" {'' if has_cv else 'hidden'} {copy_attrs('prior_resume')}</div>
<label for="cv_file" id="lbl-cv">{text('cv_opt' if has_cv else 'cv')}</label><span class="hint" id="h-cv" {copy_attrs('h_cv')}</span>
<input type="file" id="cv_file" name="cv_file" accept=".pdf" aria-describedby="h-cv" {'' if has_cv else 'required'}>
<label for="growth_file" id="lbl-gr" {copy_attrs('gr')}</label><span class="hint" id="h-gr" {copy_attrs('h_gr')}</span>
<input type="file" id="growth_file" name="growth_file" accept=".pdf,.md,.txt" aria-describedby="h-gr">
<details><summary {copy_attrs('connections_heading')}</summary>
<p id="connections-hint" class="hint" {copy_attrs('connections_intro')}</p>
<ol class="hint"><li {copy_attrs('connections_step1')}</li><li {copy_attrs('connections_step2')}</li><li {copy_attrs('connections_step3')}</li></ol></details>
<label for="connections_file" {copy_attrs('connections_label')}</label><input type="file" id="connections_file" name="connections_file" accept=".csv">
<details><summary {copy_attrs('opt_heading')}</summary>
<p class="hint" {copy_attrs('opt_intro')}</p>
<label class="check" for="preview_gemini_opt_in"><input type="checkbox" id="preview_gemini_opt_in"><span {copy_attrs('preview_consent')}</span></label>
<label for="quick_gemini_key" {copy_attrs('quick_key')}</label>
<span class="hint" id="quick-key-hint"><a href="{ai_url}" target="_blank" rel="noopener" {copy_attrs('quick_key_hint')}</a></span>
<input id="quick_gemini_key" type="password" data-placeholder="key_placeholder" placeholder="{text('key_placeholder')}" spellcheck="false" aria-describedby="quick-key-hint">
<div style="margin-top:10px"><button type="button" class="sec" id="btn-opt-only" {copy_attrs('generate')}</button></div>
<div id="opt-preview-box" hidden style="margin-top:12px">
  <label for="opt-preview-text" {copy_attrs('preview_label')}</label>
  <textarea id="opt-preview-text" rows="12" readonly style="font-family:ui-monospace,monospace;font-size:.85rem"></textarea>
  <div style="display:flex;gap:10px;margin-top:8px;flex-wrap:wrap">
    <button type="button" id="btn-adopt" {copy_attrs('apply')}</button>
    <button type="button" class="sec" id="btn-copy" {copy_attrs('copy')}</button>
  </div>
</div>
</details>
<div class="nav"><span></span><button type="button" id="btn-n2" {copy_attrs('next2')}</button></div></fieldset>
<fieldset id="step-2" hidden><legend id="leg-2" tabindex="-1" {copy_attrs('s2')}</legend>
<label for="career_preset" id="lbl-preset" {copy_attrs('preset')}</label>
<select id="career_preset" name="career_preset">{preset_options}</select>
<label for="titles" id="lbl-roles" {copy_attrs('roles')}</label><input id="titles" name="titles" value="{titles_v}" data-placeholder="roles_placeholder" placeholder="{text('roles_placeholder')}">
<label for="geo" id="lbl-geo" {copy_attrs('geo')}</label><span class="hint" id="h-geo" {copy_attrs('h_geo')}</span><input id="geo" name="geo" value="{geo_v}" aria-describedby="h-geo" required>
<label for="freq" id="lbl-freq" {copy_attrs('freq')}</label>
<select id="freq" name="freq">{freq_options}</select>
<div class="grid2">
<div><label for="min_usd" {copy_attrs('salary_usd')}</label><input id="min_usd" name="min_usd" type="number" min="0" value="{integer('min_salary_usd', 0)}"></div>
<div><label for="min_brl" {copy_attrs('salary_brl')}</label><input id="min_brl" name="min_brl" type="number" min="0" value="{integer('min_salary_brl', 0)}"></div>
<div><label for="min_fit" {copy_attrs('min_fit')}</label><input id="min_fit" name="min_fit" type="number" min="10" max="95" value="{integer('min_fit_percent', 40)}"></div>
<div><label for="max_age" {copy_attrs('max_age')}</label><input id="max_age" name="max_age" type="number" min="1" max="90" value="{integer('max_job_age_days', 30)}"></div>
</div>
<label for="utc_offset" id="lbl-utc" {copy_attrs('utc')}</label>
<select id="utc_offset" name="utc_offset">{utc_options}</select>
<div class="grid2"><div><label for="start_hour" id="lbl-ws" {copy_attrs('win_s')}</label><select id="start_hour" name="start_hour" aria-describedby="h-win">{hours(integer('start_hour', 6))}</select></div><div><label for="end_hour" id="lbl-we" {copy_attrs('win_e')}</label><select id="end_hour" name="end_hour" aria-describedby="h-win">{hours(integer('end_hour', 22))}</select></div></div>
<span class="hint" id="h-win" {copy_attrs('h_win')}</span>
<label class="check" for="senior_only"><input id="senior_only" type="checkbox" name="senior_only" value="1" {'checked' if prof.get('senior_only', True) else ''}><span {copy_attrs('senior_only')}</span></label>
<p class="hint" id="role-search-help" {copy_attrs('role_search_help')}></p>
<button type="button" class="sec" id="btn-role-search"
        aria-describedby="role-search-help" {copy_attrs('role_search')}></button>
<p id="role-search-confirmation" class="role-confirmation" tabindex="-1"
   hidden {copy_attrs('role_search_added')}></p>
<details id="role-search-results" hidden>
  <summary {copy_attrs('role_search_results')}></summary>
  <p class="hint" id="role-search-sources"></p>
  <p class="hint" id="role-search-partial" hidden {copy_attrs('role_search_partial')}></p>
  <div id="role-search-list"></div>
  <button type="button" class="sec" id="btn-role-select-all" aria-controls="role-search-list"
          hidden {copy_attrs('role_search_select_all')}></button>
  <button type="button" id="btn-role-add" hidden {copy_attrs('role_search_add')}></button>
</details>
<div id="linkedin-alert" hidden>
  <a id="linkedin-alert-link" class="sec" target="_blank" rel="noopener noreferrer"
     aria-describedby="linkedin-alert-hint linkedin-alert-roles-label linkedin-alert-roles"
     {copy_attrs('linkedin_alert_link')}></a>
  <p class="hint" id="linkedin-alert-hint" {copy_attrs('linkedin_alert_hint')}></p>
  <div class="hint"><strong id="linkedin-alert-roles-label" {copy_attrs('linkedin_alert_roles_label')}></strong></div>
  <ul class="hint linkedin-roles" id="linkedin-alert-roles" aria-labelledby="linkedin-alert-roles-label"></ul>
</div>
<div class="nav"><button type="button" class="sec" id="btn-p1" {copy_attrs('prev')}</button><button type="button" id="btn-n3" {copy_attrs('next3')}</button></div></fieldset>
<fieldset id="step-3" hidden><legend id="leg-3" tabindex="-1" {copy_attrs('s3')}</legend>
<label for="channel" id="lbl-chan" {copy_attrs('chan')}</label>
<select id="channel" name="channel">{chan_options}</select>
<details><summary id="ui-help" {copy_attrs('help')}</summary><ol class="hint"><li {copy_attrs('telegram_help')}</li><li {copy_attrs('chat_help')}</li><li {copy_attrs('gmail_help')}</li><li><a href="{ai_url}" target="_blank" rel="noopener" {copy_attrs('gemini_help')}</a></li></ol></details>
<label for="cred_id" id="lbl-id">{text('gmail_address' if is_email else 'telegram_token')}</label><input id="cred_id" name="cred_id" type="{'email' if is_email else 'password'}" autocomplete="{'username' if is_email else 'current-password'}" required>
<label for="cred_secret" id="lbl-sec">{text('gmail_password' if is_email else 'telegram_chat')}</label><input id="cred_secret" name="cred_secret" type="{'password' if is_email else 'text'}" autocomplete="{'current-password' if is_email else 'off'}" required>
<label class="check" for="gemini_opt_in"><input type="checkbox" id="gemini_opt_in" name="{GEMINI_OPT_IN_FIELD}" value="1" {'checked' if gem_active else ''} aria-describedby="h-gem"><span id="lbl-gem-consent" {copy_attrs('gem_consent')}</span></label>
<label for="gemini_key" id="lbl-gem" {copy_attrs('gem')}</label>
<span class="hint" id="h-gem" {copy_attrs('h_gem')}</span>
<input id="gemini_key" name="gemini_key" type="password" data-placeholder="key_placeholder" placeholder="{text('key_placeholder')}" spellcheck="false" aria-describedby="h-gem gemini-key-carried" autocomplete="off">
<p class="hint" id="gemini-key-carried" hidden {copy_attrs('gemini_key_carried')}></p>
<label for="github_pat" id="lbl-pat" {copy_attrs('pat_label')}</label>
<span class="hint" id="h-pat" {copy_attrs('pat_hint')}</span>
<input id="github_pat" name="github_pat" type="password" autocomplete="off" spellcheck="false" aria-describedby="h-pat">
<p class="hint" id="publication-help" {copy_attrs('publication_help')}></p>
<button type="button" class="sec" id="btn-publication-target" aria-describedby="publication-help" {copy_attrs('publication_lookup')}></button>
<div id="publication-details" hidden>
<p id="publication-destination"></p>
<input type="hidden" id="publication_repo" name="publication_repo">
<input type="hidden" id="publication_branch" name="publication_branch">
<p class="hint" id="publication-warning" {copy_attrs('publication_warning')}></p>
<label class="check" for="publish_profile"><input id="publish_profile" type="checkbox" name="publish_profile" value="1" aria-describedby="publication-destination publication-warning" disabled><span {copy_attrs('publication_confirm')}</span></label>
<label class="check" for="run_now"><input id="run_now" type="checkbox" name="run_now" value="1" aria-describedby="h-run" disabled><span id="lbl-run" {copy_attrs('pat_run_web')}</span></label>
<span class="hint" id="h-run" {copy_attrs('publication_run_warning')}></span>
</div>
<label class="check" id="optimize-on-save-option" for="optimize_resume">
  <input id="optimize_resume" type="checkbox" name="optimize_resume" value="1">
  <span {copy_attrs('optimize_on_save')}</span>
</label>
<div class="nav"><button type="button" class="sec" id="btn-p2" {copy_attrs('prev')}</button><button type="submit" id="btn-save" {copy_attrs('save')}</button></div></fieldset>
</form><section id="save-result" hidden><h2 id="save-heading" tabindex="-1"></h2>
<div id="linkedin-alert-saved" hidden>
  <p class="hint" id="linkedin-alert-hint-saved" {copy_attrs('linkedin_alert_hint')}></p>
  <div><strong id="linkedin-alert-roles-label-saved" {copy_attrs('linkedin_alert_roles_label')}></strong></div>
  <ul class="linkedin-roles" id="linkedin-alert-roles-saved" aria-labelledby="linkedin-alert-roles-label-saved"></ul>
  <a id="linkedin-alert-link-saved" target="_blank" rel="noopener noreferrer"
     aria-describedby="linkedin-alert-hint-saved linkedin-alert-roles-label-saved linkedin-alert-roles-saved"
     {copy_attrs('linkedin_alert_link')}></a>
</div></section>
<footer><span id="ui-credits" {copy_attrs('credits')}</span> (<a href="{cc_url}" target="_blank" rel="noopener" {copy_attrs('license')}</a>)</footer></main>{js_ready}</body></html>"""  # noqa: S608  # nosec B608


def _upload_payload(part: MIMEPart) -> bytes:
    # With decode=True, the email API returns bytes for leaf parts and None for multipart parts.
    return cast(bytes | None, part.get_payload(decode=True)) or b""


class SetupHandler(BaseHTTPRequestHandler):
    request_locale = "en-US"
    _response_started = False

    @staticmethod
    def _supported_locale(value):
        return value if isinstance(value, str) and value in SETUP_STRINGS else None

    def _browser_locale(self):
        languages = {locale.split("-")[0]: locale for locale in SETUP_STRINGS}
        return next(
            (languages[tag] for tag in (
                entry.partition(";")[0].strip().lower().partition("-")[0]
                for entry in self.headers.get("Accept-Language", "").split(",")
            ) if tag in languages),
            "en-US",
        )

    def _run_request(self, action, *, as_json):
        self.request_locale = "en-US"
        self.page_nonce = None
        self._response_started = False
        self.close_connection = True
        try:
            self.request_locale = self._browser_locale()
            action()
        except (BrokenPipeError, ConnectionResetError):
            # A disconnected browser cannot receive an error response.
            return
        except Exception as exc:
            logging.getLogger(__name__).warning("Setup request failed (%s)", type(exc).__name__)
            if not self._response_started:
                self._error_response(500, _setup_strings(self.request_locale)["setup_save_failed"], as_json=as_json)

    def _error_response(self, status, message, *, as_json=True):
        if as_json:
            self._json_error(status, message)
        else:
            text = html.escape(message)
            self._respond(status, "text/html; charset=utf-8", (
                f'<!doctype html><html lang="{self.request_locale}"><meta charset="utf-8">'
                f"<title>{text}</title><main><h1>{text}</h1></main></html>"
            ).encode())

    def _respond(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Language", self.request_locale)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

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
        self._response_started = True
        super().end_headers()

    def _json_response(self, status: int, data: dict) -> None:
        self._respond(status, "application/json", json.dumps(data).encode())

    def _json_error(self, status: int, message: str) -> None:
        self._json_response(status, {"error": message})

    def _deny(self, *, as_json=False):
        self._error_response(403, _setup_strings(self.request_locale)["setup_open_terminal_link"], as_json=as_json)

    def do_GET(self):
        self._run_request(self._get, as_json=False)

    def _get(self):
        if not _host_ok(self):
            self._deny()
            return
        path, _, query = self.path.partition("?")
        if path != "/":
            self._error_response(404, WIZARD_UI_STRINGS[self.request_locale]["missing_page"], as_json=False)
            return
        tokens = parse_qs(query, keep_blank_values=True).get("token", [])
        setup_token = cast(SetupServer, self.server).setup_token
        if len(tokens) != 1 or not _token_matches(tokens[0], setup_token):
            self._deny()
            return
        self.request_locale = self._supported_locale(_read_saved_profile().get("language")) or self.request_locale
        self.page_nonce = secrets.token_urlsafe(24)
        body = render_html(setup_token, self.page_nonce, self.request_locale).encode()
        self._respond(200, "text/html; charset=utf-8", body)

    def do_OPTIONS(self):
        self._run_request(
            lambda: self._error_response(
                405, WIZARD_UI_STRINGS[self.request_locale]["method_not_allowed"], as_json=False,
            ),
            as_json=False,
        )

    def do_POST(self):
        self._run_request(self._post, as_json=True)

    _publication_fields = frozenset({"github_pat", "publish_profile", "publication_repo", "publication_branch", "run_now"})

    def _post(self):
        if not _authorized(self):
            self._deny(as_json=True)
            return
        ui = WIZARD_UI_STRINGS[self.request_locale]
        lookup = self.path == "/publication-target"
        if not lookup and self.path not in (
            "/", "/preview-roles", "/discover-roles", "/optimize-resume-only", "/apply-optimized-resume",
        ):
            self._json_error(404, ui["missing_page"])
            return
        lengths = self.headers.get_all("Content-Length", [])
        header = lengths[0] if len(lengths) == 1 else "0"
        if (len(lengths) > 1 or self.headers.get("Transfer-Encoding") is not None
                or not header.isascii() or not header.isdecimal()):
            self._json_error(400, ui["request_failed"])
            return
        digits = header.lstrip("0") or "0"
        if len(digits) > 8 or int(digits) > (4096 if lookup else 16 * 1024 * 1024):
            self._json_error(413, ui["request_failed"] if lookup else f'{ui["upload_failed"]} (16 MB)')
            return
        content_len = int(digits)
        raw_b = self.rfile.read(content_len)
        content_type = self.headers.get("Content-Type", "application/octet-stream")
        if len(raw_b) != content_len:
            self._json_error(400, ui["request_failed"])
            return
        fields, files = {}, {}
        if raw_b:
            msg = BytesParser(policy=policy.default).parsebytes(
                b"Content-Type: " + content_type.encode() + b"\r\n\r\n" + raw_b
            )
            for part in msg.iter_parts():
                name, fname = part.get_param("name", header="content-disposition"), part.get_filename()
                if not isinstance(name, str) or not name:
                    continue
                if lookup and (fname or name not in ("github_pat", "lang")):
                    self._json_error(400, ui["request_failed"])
                    return
                if name in self._publication_fields and (fname or name in fields):
                    self._json_error(400, ui["request_failed"])
                    return
                if fname:
                    files[name] = (_upload_payload(part), fname)
                elif name in (GEMINI_OPT_IN_FIELD, "lang") and name in fields:
                    fields[name] = ""  # Ambiguous consent/locale is ignored.
                else:
                    content = part.get_content()
                    if isinstance(content, str):
                        fields[name] = content.strip()
        self.request_locale = self._supported_locale(fields.get("lang")) or self.request_locale
        server = cast(SetupServer, self.server)
        if lookup:
            with server.mutation_lock:
                self._publication_target(server, fields.get("github_pat", ""))
            return
        if not self._supported_locale(fields.get("lang")):
            self.request_locale = self._supported_locale(_read_saved_profile().get("language")) or self.request_locale
        if self.path == "/apply-optimized-resume":
            with server.mutation_lock:
                self._apply_preview(server)
        elif self.path == "/preview-roles":
            self._preview_roles(files)
        elif self.path == "/discover-roles":
            if not server.role_search_lock.acquire(blocking=False):
                self._json_error(409, ui["role_search_busy"])
                return
            try:
                self._discover_roles(fields, files)
            finally:
                server.role_search_lock.release()
        elif self.path == "/optimize-resume-only":
            self._optimize_preview(server, fields, files)
        else:
            with server.mutation_lock:
                self._save(server, fields, files)

    @staticmethod
    def _publication_binding(server: SetupServer, token: str) -> str:
        return hmac.digest(server.setup_token.encode(), token.encode(), "sha256").hex()

    def _publication_target(self, server: SetupServer, token: str):
        server.publication_target = None
        target = get_private_publication_target(token) if token else None
        if target is None:
            self._json_error(403, WIZARD_UI_STRINGS[self.request_locale]["publication_unverified"])
            return
        repo, branch = target
        server.publication_target = (repo, branch, self._publication_binding(server, token))
        self._json_response(200, {"repo": repo, "branch": branch})

    def _apply_preview(self, server):
        strings = optimizer_strings(self.request_locale)
        if not server.optimized_preview:
            self._json_error(400, strings["no_preview"])
            return
        resume = extract_resume_section(server.optimized_preview)
        if not resume:
            self._json_error(400, strings["invalid_preview"])
            return
        try:
            safe_opt = validate_and_extract_upload(resume.encode("utf-8"), "resume.md", max_chars=RESUME_MAX_CHARS)
        except ValueError:
            safe_opt = ""
        if not safe_opt:
            self._json_error(400, strings["invalid_preview"])
            return
        try:
            write_resume_text(Path("sanitized_resume.md"), safe_opt + "\n")
        except OSError:
            self._json_error(500, strings["adoption_failed"])
            return
        server.optimized_preview = ""
        self._json_response(200, {"message": strings["adopted"]})

    def _preview_roles(self, files):
        try:
            roles = extract_recent_roles(_read_profile_uploads(files))
            conns = parse_linkedin_connections_csv(*files["connections_file"]) if "connections_file" in files else {}
        except ValueError:
            self._json_error(400, WIZARD_UI_STRINGS[self.request_locale]["upload_failed"])
            return
        summary = WIZARD_UI_STRINGS[self.request_locale]["processed"]
        self._json_response(200, {"roles": roles, "summary": summary, "company_count": len(conns)})

    def _discover_roles(self, fields: dict, files: dict) -> None:
        ui = WIZARD_UI_STRINGS[self.request_locale]
        if set(files) - {"cv_file", "growth_file"}:
            self._json_error(400, ui["role_search_error"])
            return
        prev = _read_saved_profile()
        try:
            if files or "experience_years" not in prev:
                experience = infer_experience_and_skills(_read_profile_uploads(files))
            else:
                experience = prev["experience_years"]
            payload = {
                "experience_years": experience,
                "target_titles": [title.strip() for title in fields.get("titles", "").split(",") if title.strip()],
                "target_region": fields.get("geo", "Worldwide"),
                "career_preset": fields.get("career_preset", "auto_resume"),
                "max_job_age_days": int(fields.get("max_age") or 30),
                "utc_offset": parse_utc_offset(fields.get("utc_offset") or WIZARD_DEFAULT_OFFSETS[self.request_locale]),
                "start_hour": int(fields.get("start_hour") or 6),
                "end_hour": int(fields.get("end_hour") or 22),
                "min_salary_usd": int(fields.get("min_usd") or 0),
                "min_salary_brl": int(fields.get("min_brl") or 0),
                "senior_only": fields.get("senior_only") == "1",
            }
        except (ValueError, TypeError):
            self._json_error(400, ui["role_search_error"])
            return
        try:
            worker = subprocess.run(  # noqa: S603  # nosec B603
                [sys.executable, "-B", "-m", "role_preview"],
                input=json.dumps(payload).encode("utf-8"), capture_output=True, timeout=60, env={}, check=False,
            )
            if worker.returncode != 0:
                raise ValueError("Role preview worker failed")
            self._json_response(200, json.loads(worker.stdout))
        except (ValueError, OSError, subprocess.TimeoutExpired):
            self._json_error(503, ui["role_search_error"])

    def _optimize_preview(self, server, fields, files):
        strings = optimizer_strings(self.request_locale)
        with server.mutation_lock:
            server.preview_generation += 1
            generation = server.preview_generation
            server.optimized_preview = ""
        if fields.get(GEMINI_OPT_IN_FIELD) != "1":
            self._json_error(400, strings["disabled"])
            return
        try:
            full_txt = _read_profile_uploads(files)
        except ValueError:
            self._json_error(400, WIZARD_UI_STRINGS[self.request_locale]["upload_failed"])
            return
        stream = fields.get("progress_stream") == "1"

        def send_event(event: dict) -> None:
            if not self._response_started:
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                self.send_header("Content-Language", self.request_locale)
                self.send_header("Connection", "close")
                self.end_headers()
            self.wfile.write((json.dumps(event) + "\n").encode())
            self.wfile.flush()

        def progress(name: str) -> None:
            send_event({"progress": name})

        ok_opt, detail_opt, content_opt = generate_ats_resume_suggestion(
            fields.get("gemini_key", ""), profile_text=full_txt, gemini_opt_in=True, save_draft=False,
            locale=self.request_locale, on_progress=progress if stream else None,
        )
        if ok_opt:
            with server.mutation_lock:
                superseded = server.preview_generation != generation
                if not superseded:
                    server.optimized_preview = content_opt
            if superseded:
                if stream and self._response_started:
                    send_event({"ok": False, "error": strings["no_preview"]})
                else:
                    self._json_error(409, strings["no_preview"])
                return
        if stream and self._response_started:
            send_event({"ok": ok_opt, "message": detail_opt, "content": content_opt})
        else:
            self._json_response(200 if ok_opt else 400, {"message": detail_opt, "content": content_opt})

    def _save(self, server, fields, files):
        gemini_opt_in = fields.get(GEMINI_OPT_IN_FIELD) == "1"
        locale = self.request_locale
        gh_text = PROVISIONING_STRINGS[locale]
        token = fields.pop("github_pat", "")
        publish = fields.get("publish_profile") == "1"
        run_now = fields.get("run_now") == "1"
        ui = WIZARD_UI_STRINGS[locale]
        if publish:
            repo, branch = fields.get("publication_repo", ""), fields.get("publication_branch", "")
            expected = getattr(server, "publication_target", None)
            if not (token and expected and (repo, branch) == expected[:2]
                    and hmac.compare_digest(self._publication_binding(server, token), expected[2])):
                self._json_error(409, ui["publication_unverified"])
                return
        elif token and not verify_private_repo_guard(token):
            self._json_error(403, gh_text["pat_denied"])
            return

        prev = _read_saved_profile()
        default_offset = WIZARD_DEFAULT_OFFSETS[locale]
        try:
            utc_offset = parse_utc_offset(fields.get("utc_offset") or prev.get("utc_offset", default_offset))
        except ValueError:
            self._json_error(400, STRINGS[locale]["utc_invalid"])
            return
        try:
            net_conns = (
                parse_linkedin_connections_csv(*files["connections_file"])
                if "connections_file" in files else dict(prev.get("network_connections") or {})
            )
            full = _read_profile_uploads(files)
        except ValueError:
            self._json_error(400, WIZARD_UI_STRINGS[locale]["upload_failed"])
            return
        requested_titles = fields.get("titles", ",".join(prev.get("target_titles", [])))
        titles = [x.strip().lower() for x in requested_titles.split(",") if x.strip()]
        geo, freq = fields.get("geo", "Worldwide"), fields.get("freq", "1x")
        preset, ch = fields.get("career_preset", "auto_resume"), fields.get("channel", "telegram")
        if preset == "auto_resume" and not titles:
            titles = [title.lower() for title in extract_recent_roles(full)]
        if freq not in SCHEDULE_CRONS:
            freq = "1x"
        experience = (
            infer_experience_and_skills(full)
            if "experience_years" not in prev or "cv_file" in files or "growth_file" in files
            else prev["experience_years"]
        )
        cid, csec, gkey = fields.get("cred_id", ""), fields.get("cred_secret", ""), fields.get("gemini_key", "")
        try:
            start_h, end_h = int(fields.get("start_hour") or 6), int(fields.get("end_hour") or 22)
            min_usd, min_brl = int(fields.get("min_usd") or 0), int(fields.get("min_brl") or 0)
            min_fit, max_age = int(fields.get("min_fit") or 40), int(fields.get("max_age") or 30)
        except ValueError:
            self._json_error(400, WIZARD_UI_STRINGS[locale]["number_invalid"])
            return
        if not (0 <= start_h <= 23 and 0 <= end_h <= 23 and min_usd >= 0 and min_brl >= 0
                and 10 <= min_fit <= 95 and 1 <= max_age <= 90):
            self._json_error(400, WIZARD_UI_STRINGS[locale]["field_invalid"])
            return
        sec = (
            {"GMAIL_USER": cid, "GMAIL_APP_PASSWORD": csec.replace(" ", "")}
            if ch == "email"
            else {"TELEGRAM_TOKEN": cid, "TELEGRAM_CHAT_ID": csec}
        )
        if gemini_opt_in and gkey:
            sec["GEMINI_API_KEY"] = gkey

        profile_payload = {
            "career_preset": preset,
            "notification_channel": ch,
            "target_titles": titles,
            "target_region": geo,
            "frequency": freq,
            "schedule": freq,
            "min_salary_usd": min_usd,
            "min_salary_brl": min_brl,
            "min_fit_percent": min_fit,
            "max_job_age_days": max_age,
            "utc_offset": utc_offset,
            "start_hour": start_h,
            "end_hour": end_h,
            "senior_only": bool(fields.get("senior_only")),
            GEMINI_OPT_IN_FIELD: gemini_opt_in,
            "experience_years": experience,
            "network_connections": net_conns,
            "language": locale,
        }
        profile_json = json.dumps(profile_payload, indent=2)
        publication = None
        if publish:
            # Re-sanitize existing local résumé content too; never use the optimizer draft here.
            full = sanitize_pii(full)
            if not full.strip():
                self._json_error(400, ui["resume_required"])
                return
        if publish or "cv_file" in files or "growth_file" in files:
            resume_text = full.rstrip("\n") + "\n" if publish else full + "\n"
            try:
                validate_saved_resume(resume_text)
            except ValueError:
                self._json_error(400, ui["upload_failed"])
                return
            if publish:
                publication = (repo, branch, profile_json, resume_text)
                server.publication_target = None
            write_resume_text(Path("sanitized_resume.md"), resume_text)
        write_resume_text(Path("user_profile.json"), profile_json)
        server.preview_generation += 1
        server.optimized_preview = ""
        update_schedule_cron(freq)
        toggle_audit_schedule(gemini_opt_in)
        ok_msg = test_email(cid, csec.replace(" ", "")) if ch == "email" else test_telegram(cid, csec)

        wfs = []
        if publication is not None and run_now:
            wfs = ["job_monitor.yml", "weekly_audit.yml"] if gemini_opt_in else ["job_monitor.yml"]
        opt_msg = ""
        if fields.get("optimize_resume") == "1":
            opt_msg = optimizer_strings(locale)["disabled"]
            if gemini_opt_in:
                _, opt_msg, _ = generate_ats_resume_suggestion(
                    gkey, profile_text=full, gemini_opt_in=gemini_opt_in, locale=locale,
                )

        msg_sec = gh_text["pat_manual"]
        if token:
            result = (push_secrets_and_trigger(sec, wfs, token=token, publication=publication)
                      if publication is not None else push_secrets_and_trigger(sec, [], token=token))
            msg_sec = " ".join(provisioning_messages(locale, result))
        if run_now and publication is None:
            msg_sec += " " + ui["publication_run_skipped"]
        details = [ui["notification_result"].format(result=ui["notification_success" if ok_msg else "notification_failure"])]
        if opt_msg:
            details.append(ui["draft_result"].format(result=opt_msg))
        details.append(ui["github_result"].format(result=msg_sec))
        self._json_response(200, {"title": ui["saved"], "details": details})


def main():
    with SetupServer(("127.0.0.1", 8765)) as server:
        url = f"http://127.0.0.1:{server.server_port}/?token={server.setup_token}"
        print(f"Web setup server running at {url} (Press Ctrl+C to stop)", flush=True)
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == "__main__":
    main()
