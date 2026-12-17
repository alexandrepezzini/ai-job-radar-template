import os
import json
import html
import webbrowser
import hmac
import hashlib
import re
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
    suggest_adjacent_titles,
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
    GEMINI_OPT_IN_FIELD, GeminiRequestError, _gemini_error_message,
    extract_resume_section, generate_ats_resume_suggestion,
    analyze_ats, ats_prompt, optimizer_strings, profile_has_gemini_consent,
    tailor_ats_with_gemini, write_resume_text,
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
        self.review_secret = secrets.token_bytes(32)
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
const reviewUploads=['cv_file','growth_file'];
let reviewVersion=0;
let reviewId='';
function resetOfflineReview(){
  reviewVersion++;
  reviewId='';
  byId('offline-review-box').hidden=true;
  for(const id of reviewUploads){
    const editor=byId('review-'+id);
    editor.value='';
    editor.closest('div').hidden=true;
  }
  byId('btn-offline-review').disabled=Boolean(operation?.button.id==='btn-offline-review')||
    !reviewUploads.some(id=>byId(id).files.length);
}
async function reviewOfflineUploads(){
  if(operation||!reviewUploads.some(id=>byId(id).files.length))return;
  const version=reviewVersion;
  const selection=reviewUploads.map(id=>byId(id).files[0]);
  startOperation(byId('btn-offline-review'),'analyzing');
  const isCurrent=()=>version===reviewVersion&&reviewUploads.every((id,i)=>byId(id).files[0]===selection[i]);
  try{
    const res=await setupPost('/preview-roles',uploadFiles(reviewUploads));
    const data=await responseData(res);
    if(!isCurrent())return;
    if(!res.ok){showError('upload_failed',{text:data.error});return;}
    if(typeof data.review_id!=='string'||!data.review_id||
        !reviewUploads.every((id,i)=>!selection[i]||typeof data.reviews?.[id]==='string')){
      showError('upload_failed');return;
    }
    reviewId=data.review_id;
    for(const [i,id] of reviewUploads.entries()){
      const editor=byId('review-'+id);
      editor.value=selection[i]?data.reviews[id]:'';
      editor.closest('div').hidden=!selection[i];
    }
    byId('offline-review-box').hidden=false;
    announce('processed');
    byId('review-'+reviewUploads.find((_,i)=>selection[i])).focus();
  }catch{if(isCurrent())showError('upload_failed');}
  finally{
    endOperation();
    byId('btn-offline-review').disabled=!reviewUploads.some(id=>byId(id).files.length);
  }
}
const SESSION_KEY_PREFIX='ai-job-radar:session-key:';
const sessionKeyMem=new Map();
function sessionKeyGet(name){
  let raw='';
  try{raw=sessionStorage.getItem(SESSION_KEY_PREFIX+name)||'';}
  catch{raw=sessionKeyMem.get(name)||'';}
  return typeof raw==='string'?raw.trim():'';
}
function sessionKeySet(name,value){
  const cleaned=typeof value==='string'?value.trim():'';
  if(!cleaned){sessionKeyClear(name);return;}
  sessionKeyMem.set(name,cleaned);
  try{sessionStorage.setItem(SESSION_KEY_PREFIX+name,cleaned);}catch{}
}
function sessionKeyClear(name){
  sessionKeyMem.delete(name);
  try{sessionStorage.removeItem(SESSION_KEY_PREFIX+name);}catch{}
}
function renderSessionKeyBars(){
  const hasGemini=Boolean(sessionKeyGet('gemini'));
  const hasGithub=Boolean(sessionKeyGet('github'));
  const hasNotify=Boolean(sessionKeyGet('telegramToken')||sessionKeyGet('telegramChatId')||
    sessionKeyGet('gmailUser')||sessionKeyGet('gmailPassword'));
  for(const id of ['ats-session-bar','quick-gemini-session','step3-gemini-session']){
    const bar=byId(id);if(bar)bar.hidden=!hasGemini;
  }
  const ghBar=byId('github-session-bar');if(ghBar)ghBar.hidden=!hasGithub;
  const nBar=byId('notify-session-bar');if(nBar)nBar.hidden=!hasNotify;
}
function clearGeminiSessionKey(){
  sessionKeyClear('gemini');
  for(const id of ['ats-key','quick_gemini_key','gemini_key']){const el=byId(id);if(el)el.value='';}
  byId('gemini-key-carried').hidden=true;
  renderSessionKeyBars();
  announce('session_keys_cleared');
}
async function runOptimizeOnly(){
  if(operation)return;
  const cv=byId('cv_file');
  const consent=byId('preview_gemini_opt_in');
  const key=byId('quick_gemini_key');
  const keyValue=key.value.trim()||sessionKeyGet('gemini');
  if(!HAS_CV&&!cv.files.length){showError('resume_required',{field:cv});return;}
  if(!consent.checked){showError('allow_preview',{field:consent});return;}
  if(!keyValue){showError('key_required',{field:key});return;}
  sessionKeySet('gemini',keyValue);
  renderSessionKeyBars();
  byId('opt-preview-text').value='';
  byId('opt-preview-box').hidden=true;
  startOperation(byId('btn-opt-only'),'generating');
  try{
    const fd=uploadFiles(['cv_file','growth_file']);
    fd.append('gemini_key',keyValue);
    fd.append('gemini_opt_in','1');
    consent.checked=false;
    key.value='';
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
    for(const id of reviewUploads)byId(id).value='';
    resetOfflineReview();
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
  if(typeof updateAtsA4Pagination==='function'&&!byId('ats-result').hidden)updateAtsA4Pagination();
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
  const key=byId('quick_gemini_key').value.trim()||sessionKeyGet('gemini');
  byId('gemini_key').value=key;
  byId('gemini-key-carried').hidden=!key;
  renderSessionKeyBars();
}
function showStep(n,focusHeading=true){
  if(n===3)carryGeminiKey();
  if(n===2)updateLinkedInAlertLinks();
  CUR_STEP=n;
  for(const i of [1,2,3])byId('step-'+i).hidden=i!==n;
  updateProg(n);
  if(focusHeading)byId('leg-'+n).focus();
}
let titleSuggestionRevision=0;
function clearTitleSuggestions(){
  titleSuggestionRevision++;
  byId('adjacent-titles').replaceChildren();
}
async function suggestTitles(){
  if(operation)return;
  clearTitleSuggestions();
  const revision=titleSuggestionRevision;
  const field=byId('titles'), button=byId('btn-suggest-titles');
  const data=uploadFiles(reviewUploads);
  data.set('titles',field.value);
  startOperation(button,'analyzing');
  try{
    const response=await setupPost('/suggest-titles',data);
    const result=await responseData(response);
    if(revision!==titleSuggestionRevision)return;
    if(!response.ok){showError('role_search_error');return;}
    for(const title of result.titles){
      const chip=document.createElement('button'), verb=document.createElement('span');
      chip.type='button';chip.className='sec';
      verb.dataset.i18n='add_role_title';verb.textContent=t('add_role_title');
      chip.append('+ ',verb,' ',title);
      chip.addEventListener('click',()=>{
        const selected=field.value.split(',').map(value=>value.trim()).filter(Boolean);
        const key=value=>value.toLowerCase().replace(/\s+/g,' ');
        if(!selected.some(value=>key(value)===key(title))){
          field.value=[...selected,title].join(', ');
          field.dispatchEvent(new Event('input',{bubbles:true}));
          announce('role_search_added');
        }
        button.focus();
      });
      byId('adjacent-titles').append(chip);
    }
    announce(result.titles.length?'role_search_ready':'role_search_empty');
  }catch{if(revision===titleSuggestionRevision)showError('role_search_error');}
  finally{endOperation();}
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
  const savedId=sessionKeyGet(em?'gmailUser':'telegramToken');
  const savedSec=sessionKeyGet(em?'gmailPassword':'telegramChatId');
  if(!byId('cred_id').value&&savedId)byId('cred_id').value=savedId;
  if(!byId('cred_secret').value&&savedSec)byId('cred_secret').value=savedSec;
  renderSessionKeyBars();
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
function parsedPublicationRepository(){
  const field=byId('github_repository');
  const raw=field.value.trim();
  const url=/^https:\/\/github\.com\/([^/]+\/[^/]+)\/?$/i.exec(raw);
  const name=url?url[1].replace(/\.git$/i,''):raw;
  const valid=/^[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?\/[a-z0-9_.-]{1,100}$/i.test(name) &&
    !['.','..'].includes(name.split('/')[1]) && name.toLowerCase()!=='alexandrepezzini/ai-job-radar-template';
  field.setAttribute('aria-invalid',String(Boolean(raw)&&!valid));
  const preview=byId('repository-preview');
  preview.hidden=!valid;
  preview.textContent=valid?name:'';
  return valid?name:'';
}
async function lookupPublicationTarget(){
  if(operation)return;
  resetPublication();
  const pat=byId('github_pat');
  const token=pat.value.trim()||sessionKeyGet('github');
  const repository=byId('github_repository');
  const name=parsedPublicationRepository();
  if(repository.value.trim()&&!name){showError('publication_repository_invalid',{field:repository});return;}
  if(!token){showError('publication_token_required',{field:pat});return;}
  sessionKeySet('github',token);
  renderSessionKeyBars();
  startOperation(byId('btn-publication-target'),'publication_checking');
  try{
    const fd=new FormData();
    fd.append('github_pat',token);
    fd.append('github_repository',name);
    fd.append('lang',langSelect.value);
    const res=await setupPost('/publication-target',fd);
    const data=await responseData(res);
    const activeToken=pat.value.trim()||sessionKeyGet('github');
    if(activeToken!==token||parsedPublicationRepository()!==name){announce(null);return;}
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
    if(reviewId){
      formData.set('review_id',reviewId);
      for(const id of reviewUploads){
        if(byId(id).files.length)formData.set('review_'+id,byId('review-'+id).value);
      }
    }
    const em=byId('channel').value==='email';
    if(byId('cred_id').value.trim())sessionKeySet(em?'gmailUser':'telegramToken',byId('cred_id').value.trim());
    if(byId('cred_secret').value.trim())sessionKeySet(em?'gmailPassword':'telegramChatId',byId('cred_secret').value.trim());
    const effectiveGemini=byId('gemini_key').value.trim()||sessionKeyGet('gemini');
    if(byId('gemini_opt_in').checked&&effectiveGemini){
      sessionKeySet('gemini',effectiveGemini);
      formData.set('gemini_key',effectiveGemini);
    }else if(!byId('gemini_opt_in').checked){
      formData.delete('gemini_key');
    }
    const effectivePat=byId('github_pat').value.trim()||sessionKeyGet('github');
    if(effectivePat){
      sessionKeySet('github',effectivePat);
      formData.set('github_pat',effectivePat);
    }
    renderSessionKeyBars();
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
const themeSelect=byId('theme-sel');
const themeStorageKey='ai-job-radar-theme';
function applyTheme(value){
  const manual=value==='light'||value==='dark';
  themeSelect.value=manual ? value : 'auto';
  if(manual)document.documentElement.dataset.theme=value;
  else document.documentElement.removeAttribute('data-theme');
}
try{applyTheme(localStorage.getItem(themeStorageKey));}
catch{applyTheme('auto');}
themeSelect.addEventListener('change',()=>{
  applyTheme(themeSelect.value);
  try{
    if(themeSelect.value==='auto')localStorage.removeItem(themeStorageKey);
    else localStorage.setItem(themeStorageKey,themeSelect.value);
  }catch{/* The page still uses the selected theme when storage is unavailable. */}
});
langSelect.addEventListener('change',()=>{setLang(langSelect.value);renderPublicationTarget();});
byId('quick_gemini_key').addEventListener('input',()=>{
  const v=byId('quick_gemini_key').value.trim();
  if(v)sessionKeySet('gemini',v);
  renderSessionKeyBars();
});
byId('ats-key').addEventListener('input',()=>{
  const v=byId('ats-key').value.trim();
  if(v)sessionKeySet('gemini',v);
  renderSessionKeyBars();
});
byId('gemini_key').addEventListener('input',()=>{
  finalGeminiKeyEdited=true;
  byId('gemini-key-carried').hidden=true;
  const v=byId('gemini_key').value.trim();
  if(v)sessionKeySet('gemini',v);
  renderSessionKeyBars();
});
byId('github_pat').addEventListener('input',()=>{
  resetPublication();
  const v=byId('github_pat').value.trim();
  if(v)sessionKeySet('github',v);
  renderSessionKeyBars();
});
for(const id of ['cred_id','cred_secret'])byId(id).addEventListener('input',()=>{
  const em=byId('channel').value==='email';
  const v=byId(id).value.trim();
  if(v)sessionKeySet(id==='cred_id'?(em?'gmailUser':'telegramToken'):(em?'gmailPassword':'telegramChatId'),v);
  renderSessionKeyBars();
});
for(const id of ['ats-clear-key','quick-clear-gemini','step3-clear-gemini']){
  byId(id)?.addEventListener('click',clearGeminiSessionKey);
}
byId('clear-github-pat')?.addEventListener('click',()=>{
  sessionKeyClear('github');
  byId('github_pat').value='';
  resetPublication();
  renderSessionKeyBars();
  announce('session_keys_cleared');
});
byId('clear-notify-keys')?.addEventListener('click',()=>{
  for(const k of ['telegramToken','telegramChatId','gmailUser','gmailPassword'])sessionKeyClear(k);
  byId('cred_id').value='';
  byId('cred_secret').value='';
  renderSessionKeyBars();
  announce('session_keys_cleared');
});
byId('github_repository').addEventListener('input',()=>{resetPublication();parsedPublicationRepository();});
byId('btn-role-search').addEventListener('click',searchMoreRoles);
byId('btn-suggest-titles').addEventListener('click',suggestTitles);
byId('titles').addEventListener('input',clearTitleSuggestions);
for(const id of reviewUploads)byId(id).addEventListener('change',clearTitleSuggestions);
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
byId('channel').addEventListener('change',()=>{
  clearError();
  byId('cred_id').value='';
  byId('cred_secret').value='';
  toggleChannel();
});
for(const type of ['input','change'])form.addEventListener(type,event=>{
  if(event.target===currentError?.field)clearError();
});
for(const id of reviewUploads)byId(id).addEventListener('change',resetOfflineReview);
byId('btn-offline-review').addEventListener('click',reviewOfflineUploads);
resetOfflineReview();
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
let atsReview='';
let atsMarkdown='';
let atsRevision=0;
let atsRequest;
function clearAts(){
  atsRevision++;
  atsRequest?.abort();
  atsReview=atsMarkdown='';
  byId('ats-prompt').value='';
  byId('ats-review').checked=false;
  byId('ats-result').hidden=true;
  byId('ats-prompt').removeAttribute('aria-busy');
  byId('ats-status').textContent='';
  byId('ats-feedback').dataset.tone='info';
  byId('ats-feedback').querySelector('[role=status]').textContent='';
  byId('ats-feedback').querySelector('[role=alert]').textContent='';
  clearAtsA4Markers();
  byId('ats-sheet').replaceChildren();
  byId('ats-a4-count').textContent='';
}
const A4_PRINT_W_PX=(178*96)/25.4;
const A4_PRINT_H_PX=(273*96)/25.4;
function clearAtsA4Markers(){
  const sheet=byId('ats-sheet');
  delete sheet.dataset.a4FirstLabel;
  for(const node of sheet.querySelectorAll('[data-a4-break-label]'))delete node.dataset.a4BreakLabel;
}
function updateAtsA4Pagination(){
  const sheet=byId('ats-sheet');
  const toggle=byId('ats-a4-toggle');
  const countNode=byId('ats-a4-count');
  const enabled=toggle?toggle.checked:true;
  sheet.dataset.a4Preview=enabled?'true':'false';
  clearAtsA4Markers();
  const nodes=[...sheet.querySelectorAll(':scope > header, :scope > section > h3, :scope > section > h4, :scope > section > p, :scope > section > ul > li, :scope > h3, :scope > h4, :scope > p, :scope > ul > li')];
  if(!nodes.length){countNode.textContent='';return;}
  const csSheet=getComputedStyle(sheet);
  const innerW=Math.max(1,sheet.clientWidth-parseFloat(csSheet.paddingLeft)-parseFloat(csSheet.paddingRight));
  const scale=innerW<A4_PRINT_W_PX?A4_PRINT_W_PX/innerW:1;
  const pageH=A4_PRINT_H_PX*scale;
  let page=1,used=0;
  const breaks=[];
  const heights=nodes.map(n=>{
    const cs=getComputedStyle(n);
    return n.getBoundingClientRect().height+(parseFloat(cs.marginTop)||0)+(parseFloat(cs.marginBottom)||0);
  });
  for(let i=0;i<nodes.length;i++){
    const h=heights[i];
    const keep=/^H[2-4]$/u.test(nodes[i].tagName)&&i+1<nodes.length;
    const needed=keep?h+heights[i+1]:h;
    if(used>0&&used+needed>pageH){page++;breaks.push({index:i,page});used=h;}
    else used+=h;
  }
  sheet.dataset.a4FirstLabel=format('ats_a4_page_label',{page:1});
  for(const item of breaks){
    nodes[item.index].dataset.a4BreakLabel=format('ats_a4_page_label',{page:item.page});
  }
  countNode.textContent=page===1?t('ats_a4_pages_one'):format('ats_a4_pages_many',{count:page});
}
function atsFeedback(tone,message){
  const banner=byId('ats-feedback');
  banner.dataset.tone=tone;
  banner.querySelector('[role=status]').textContent=tone==='error'?'':message;
  banner.querySelector('[role=alert]').textContent=tone==='error'?message:'';
}
function isAtsPaginationLine(line){
  const trimmed=line.trim();
  if(!trimmed||trimmed.length>40)return false;
  if(/^(?:[-–—|•·]\s*)?(?:page|p[aá]gina|p[aá]g\.?)\s*\d{1,3}(?:\s*(?:of|de|\/)\s*\d{1,3})?(?:\s*[-–—|•·])?$/iu.test(trimmed))return true;
  if(/^[-–—]\s*\d{1,3}\s*[-–—]$/u.test(trimmed))return true;
  const m=trimmed.match(/^(?:[-–—|•·]\s*)?(\d{1,3})\s*(?:of|de)\s*(\d{1,3})(?:\s*[-–—|•·])?$/iu);
  if(!m)return false;
  const cur=Number(m[1]),tot=Number(m[2]);
  return cur>=1&&tot>=cur&&tot<=99;
}
function cleanInlineMd(text){
  return text.replace(/\*\*([^*]+)\*\*/gu,'$1').replace(/__([^_]+)__/gu,'$1');
}
function renderAtsPreview(markdown,contact){
  const sheet=byId('ats-sheet');
  sheet.replaceChildren();
  const add=(parent,tag,text='')=>{
    const node=document.createElement(tag);node.textContent=text;parent.append(node);return node;
  };
  const lines=contact.split('\n').map(line=>line.trim()).filter(Boolean);
  if(lines.length){
    const header=add(sheet,'header');
    add(header,'h2',lines[0]);
    if(lines.length>1)add(header,'p',lines.slice(1).join(' · '));
  }
  const isCont=(prev,next)=>{
    if(!prev||!next||/^[-*•]\s+/u.test(next)||/^#{1,6}\s+/u.test(next))return false;
    if(/[\p{L}]-$/u.test(prev)||/[,;:(/&+]$/u.test(prev))return true;
    if(/^(?:\p{Ll}|\()/u.test(next))return true;
    return (prev.length>=45&&!/[.!?]$/u.test(prev))||(prev.length>=45&&next.length>=45);
  };
  const secRe=/^(summary|professional summary|career summary|profile|core skills|skills|technical skills|experience|work experience|professional experience|education|certifications|licenses (&|and) certifications|languages|projects|achievements|key achievements|resumo|resumo profissional|competências|competências técnicas|habilidades técnicas|experiência|experiência profissional|experiencia profissional|formação|formação acadêmica|educação|certificações|certificações e cursos|idiomas|projetos|realizações|perfil|perfil profesional|resumen|resumen profesional|habilidades|experiencia|experiencia profesional|experiencia laboral|educación|formación académica|certificaciones|proyectos|logros)$/iu;
  let section=sheet,list,lastNode,lastRaw='';
  const content=contact&&markdown.startsWith(contact)?markdown.slice(contact.length):markdown;
  for(const source of content.split('\n')){
    const line=source.trim();
    if(!line){list=undefined;lastNode=undefined;lastRaw='';continue;}
    if(isAtsPaginationLine(line))continue;
    const heading=cleanInlineMd(line.replace(/^#+\s*/u,'').replace(/:$/u,'').trim());
    if(secRe.test(heading)){
      section=add(sheet,'section');add(section,'h3',heading);list=undefined;lastNode=undefined;lastRaw='';
    }else if(/^###+\s+/u.test(line)){
      list=undefined;const role=cleanInlineMd(line.replace(/^#+\s*/u,'').trim());lastNode=add(section,'h4',role);lastRaw=role;
    }else if(/^[-*•]\s+/u.test(line)){
      list??=add(section,'ul');const txt=cleanInlineMd(line.replace(/^[-*•]\s+/u,''));lastNode=add(list,'li',txt);lastRaw=txt;
    }else if(lastNode&&isCont(lastRaw,line)){
      const cleaned=cleanInlineMd(line);
      lastNode.textContent=/[\p{L}]-$/u.test(lastRaw)&&/^\p{Ll}/u.test(cleaned)?lastNode.textContent+cleaned:lastNode.textContent+' '+cleaned;
      lastRaw=cleaned;
    }else{list=undefined;const cleaned=cleanInlineMd(line.replace(/^#+\s*/u,''));lastNode=add(section,'p',cleaned);lastRaw=cleaned;}
  }
}
let atsAutoContact='';
function updateAtsContact(){
  const contact=byId('ats-contact');
  const lines=byId('ats-resume').value.split('\n').slice(0,12);
  const next=lines.filter((line,index)=>!/^\s*[-*•]\s/u.test(line)&&(
    /@|linkedin\.com\/in\/|^\s*(name|nome|nombre|phone|teléfono|telefone|location|localização|ubicación)\s*:|^\s*\+?[\d ().-]{10,}$/iu.test(line)||
    !index&&/^[\p{Lu}][\p{L}'-]+(?: [\p{Lu}][\p{L}'-]+){1,3}$/u.test(line)&&
      !/^(professional summary|work experience|core skills)$/iu.test(line))).join('\n').slice(0,1500);
  if(!contact.value||contact.value===atsAutoContact)contact.value=next;
  atsAutoContact=next;
  clearAts();
}
async function runAts(tailor){
  const keyValue=byId('ats-key').value.trim()||sessionKeyGet('gemini');
  if(tailor&&(!atsReview||!byId('ats-review').checked))return;
  if(tailor&&!keyValue){atsFeedback('error',t('key_required'));byId('ats-key').focus();return;}
  atsRequest?.abort();
  const controller=new AbortController();
  atsRequest=controller;
  const revision=++atsRevision;
  const data=new FormData();
  data.set('lang',langSelect.value);
  data.set('ats_resume',byId('ats-resume').value);
  data.set('ats_job',byId('ats-job').value);
  data.set('ats_contact',byId('ats-contact').value);
  if(tailor){
    sessionKeySet('gemini',keyValue);
    renderSessionKeyBars();
    data.set('ats_confirm','1');
    data.set('ats_review',atsReview);
    data.set('ats_key',keyValue);
    byId('ats-key').value='';
  }
  byId('ats-review').checked=false;
  byId('ats-prompt').setAttribute('aria-busy','true');
  if(tailor)atsFeedback('progress',t('ats_progress'));
  try{
    const response=await fetch('/ats-optimize',{method:'POST',headers:{'X-Setup-Token':SETUP_TOKEN},
      mode:'same-origin',redirect:'error',body:data,signal:controller.signal});
    const result=await responseData(response);
    if(!response.ok){
      if(revision===atsRevision)atsFeedback('error',result.error||t('request_failed'));
      return;
    }
    if(revision!==atsRevision)return;
    atsReview=result.review;
    atsMarkdown=result.markdown;
    renderAtsPreview(atsMarkdown,result.contact);
    byId('ats-review').disabled=!result.review;
    byId('ats-tailor').disabled=!result.review;
    if(!result.review)atsFeedback('error',t('ats_blocked'));
    else if(tailor){
      const unverified=Array.isArray(result.unverified_numbers)?result.unverified_numbers:[];
      if(unverified.length)atsFeedback('warning',format('ats_success_verify',{numbers:unverified.join(', ')}));
      else atsFeedback('success',t('ats_success'));
    }
    byId('ats-prompt').value=result.prompt;
    byId('ats-matched').textContent=result.matched.join(', ')||t('ats_none');
    byId('ats-gaps').textContent=result.gaps.join(', ')||t('ats_none');
    byId('ats-status').textContent=t('ats_counts')+' — '+result.counts.join(' / ')+
      (result.hazards?' — '+t('ats_hazard'):'');
    byId('ats-result').hidden=false;
    updateAtsA4Pagination();
  }catch{
    if(revision===atsRevision)atsFeedback('error',t('request_failed'));
  }finally{
    if(revision===atsRevision)byId('ats-prompt').removeAttribute('aria-busy');
  }
}
for(const id of ['ats-job','ats-contact'])byId(id).addEventListener('input',clearAts);
byId('ats-resume').addEventListener('input',updateAtsContact);
byId('ats-a4-toggle').addEventListener('change',updateAtsA4Pagination);
let atsResizeFrame=0;
window.addEventListener('resize',()=>{
  if(byId('ats-result').hidden||atsResizeFrame)return;
  atsResizeFrame=requestAnimationFrame(()=>{atsResizeFrame=0;updateAtsA4Pagination();});
});
byId('ats-print').addEventListener('click',()=>{
  document.body.classList.add('ats-printing');
  const article=byId('ats-sheet').cloneNode(true);
  article.id='ats-print-sheet';
  document.body.append(article);
  window.addEventListener('afterprint',()=>{article.remove();document.body.classList.remove('ats-printing');},{once:true});
  window.print();
});
byId('ats-analyze').addEventListener('click',()=>runAts(false));
byId('ats-tailor').addEventListener('click',()=>runAts(true));
byId('ats-download').addEventListener('click',()=>{
  const url=URL.createObjectURL(new Blob([atsMarkdown],{type:'text/markdown'}));
  const link=document.createElement('a');
  link.href=url;
  link.download='ats-resume.md';
  link.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
});
window.addEventListener('pagehide',()=>{
  clearAts();
  atsAutoContact='';
  byId('ats-print-sheet')?.remove();
  document.body.classList.remove('ats-printing');
  for(const id of ['ats-resume','ats-job','ats-key','ats-contact'])byId(id).value='';
});
form.addEventListener('submit',onSaveSubmit);
setLang(langSelect.value);
renderSessionKeyBars();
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


_REVIEW_UPLOADS = ("cv_file", "growth_file")
_REVIEW_FIELDS = frozenset({"review_id", *(f"review_{name}" for name in _REVIEW_UPLOADS)})
type SetupUploads = dict[str, tuple[bytes, str]]


def _profile_upload_parts(files: SetupUploads, edits: dict[str, str] | None = None) -> dict[str, str]:
    parts = {}
    for name in _REVIEW_UPLOADS:
        if name not in files:
            continue
        if edits is not None and name in edits:
            # This text is untrusted even though the server generated the original preview.
            parts[name] = validate_and_extract_upload(edits[name].encode("utf-8"), "review.txt", max_chars=RESUME_MAX_CHARS)
        else:
            parts[name] = validate_and_extract_upload(*files[name], max_chars=RESUME_MAX_CHARS, growth=name == "growth_file")
    return parts


def _combine_profile_uploads(parts: dict[str, str], saved: str) -> str:
    text = "# Sanitized Professional Profile\n\n" + parts["cv_file"] if "cv_file" in parts else saved
    growth = parts.get("growth_file")
    return text + "\n\n## Growth\n" + growth if growth else text


def _read_profile_uploads(files: SetupUploads) -> str:
    saved = "" if "cv_file" in files else read_saved_resume("sanitized_resume.md")
    parts = _profile_upload_parts(files)
    if parts.get("growth_file") == "":
        return _combine_profile_uploads(parts, saved) + "\n\n## Growth\n"
    return _combine_profile_uploads(parts, saved)


def _offline_review_id(server: SetupServer, files: SetupUploads, saved: str) -> str:
    # Bind editable text to the exact validated document selection and any reused local CV.
    # Keep neither the uploads nor the preview contents in server state.
    binding = [(name, files[name][1], hashlib.sha256(files[name][0]).hexdigest())
               for name in _REVIEW_UPLOADS if name in files]
    payload = json.dumps([binding, hashlib.sha256(saved.encode("utf-8")).hexdigest()]).encode()
    return hmac.digest(server.review_secret, b"offline-review\0" + payload, "sha256").hex()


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

    dark_palette = """
  color-scheme:dark;
  --canvas:#101922;--surface:#172532;--soft:#203240;--hero:#18333e;
  --ink:#eef5fa;--muted:#bbcedb;--edge:#3b5364;--control:#7894a7;
  --accent:#a9e7ef;--primary:#9bdfeb;--on-primary:#082b37;--focus:#ffda8b;
  --track:#344d5e;--trust:#203f4b;--error:#ffb4be;--error-bg:#472936;--success:#b3ebcc;--success-bg:#203e34;
  --shadow:0 12px 32px rgb(0 0 0 / .26);
"""

    # This renders HTML form controls and CSS, not SQL.
    return f"""<!doctype html><html lang="{HTML_LANG[locale]}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{text('document_title')}</title><style nonce="{nonce_attr}">
:root{{
  color-scheme:light;
  --canvas:#edf3f8;--surface:#fff;--soft:#f1f6fa;--hero:#e2f1f5;
  --ink:#142638;--muted:#465969;--edge:#b9c9d5;--control:#647a8b;
  --accent:#09576a;--primary:#09576a;--on-primary:#fff;--focus:#175bc3;
  --track:#d2e0ea;--trust:#f1fbff;--error:#a12234;--error-bg:#fcebef;--success:#175940;--success-bg:#e6f5ee;
  --shadow:0 12px 32px rgb(22 46 63 / .09);
  --radius-card:20px;--radius-control:10px;--pill:999px;
  --gutter:clamp(12px,4vw,36px);--inset:clamp(14px,4vw,32px);--target:44px;
}}
@media (prefers-color-scheme:dark){{
  :root:not([data-theme]){{{dark_palette}}}
}}
:root[data-theme="dark"]{{{dark_palette}}}
*,*::before,*::after{{box-sizing:border-box}}
body{{margin:0;background:var(--canvas);color:var(--ink);font:1rem/1.55 system-ui,sans-serif}}
main{{max-inline-size:50rem;margin-inline:auto;padding:var(--gutter)}}
.hero,.card{{border:1px solid var(--edge);border-radius:var(--radius-card);padding:var(--inset);box-shadow:var(--shadow)}}
.hero{{background:var(--hero);margin-block-end:clamp(12px,3vw,24px)}}
.hero-tools{{display:flex;flex-wrap:wrap;align-items:center;justify-content:flex-end;gap:8px}}
.hero-tools select{{inline-size:auto;max-inline-size:100%;margin:0;border-radius:var(--pill);padding-inline:14px;font-size:.9rem}}
.theme-control{{display:flex;flex-wrap:wrap;align-items:center;gap:8px;max-inline-size:100%;margin:0;font-size:.9rem}}
.hero-brand{{display:flex;align-items:center;gap:clamp(12px,3vw,24px);margin-block:8px 14px}}
.radar{{display:block;flex:none;inline-size:clamp(50px,16vw,96px);color:var(--accent)}}
h1{{font-size:clamp(1.55rem,1rem + 2.4vw,2.7rem);line-height:1.12;letter-spacing:-.03em;margin:0;overflow-wrap:anywhere}}
.trust{{display:flex;align-items:flex-start;gap:10px;background:var(--trust);border:1px solid var(--edge);border-radius:var(--radius-control);padding:10px 12px;font-size:.875rem}}
.trust svg{{flex:none;margin-block-start:.15em;color:var(--accent)}}
.card{{background:var(--surface)}}
#progress{{padding-block-end:16px;margin-block-end:16px;border-block-end:1px solid var(--edge)}}
.prog-meta{{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;color:var(--muted);font-weight:700;font-size:.875rem}}
.step-markers{{display:flex;gap:6px}}
.step-markers span{{display:grid;place-items:center;inline-size:1.65rem;block-size:1.65rem;border:1px solid var(--edge);border-radius:50%;background:var(--soft);font-variant-numeric:tabular-nums}}
#progress:has(#pbar[aria-valuenow="33"]) .step-markers span:nth-child(1),
#progress:has(#pbar[aria-valuenow="66"]) .step-markers span:nth-child(2),
#progress:has(#pbar[aria-valuenow="100"]) .step-markers span:nth-child(3){{background:var(--primary);color:var(--on-primary);border-color:var(--primary)}}
.prog-wrap{{background:var(--track);height:6px;border-radius:var(--pill);overflow:hidden;margin-block-start:10px}}
.prog-bar{{background:var(--primary);height:100%;width:33%;border-radius:inherit}}
@media (prefers-reduced-motion:no-preference){{.prog-bar{{transition:width .18s ease-out}}}}
fieldset{{min-inline-size:0;border:0;padding:0;margin:0}}[hidden]{{display:none!important}}
legend,h2{{max-inline-size:100%;padding:0;font-size:clamp(1.2rem,1rem + 1vw,1.55rem);line-height:1.25;color:var(--ink);overflow-wrap:anywhere}}
legend{{font-weight:750;margin-block-end:4px}}
label{{display:block;font-weight:650;margin-block-start:14px}}
.hint{{display:block;font-size:.875rem;color:var(--muted);margin-block-start:2px;overflow-wrap:anywhere}}
a{{color:var(--accent);text-underline-offset:.18em}}
input,select,textarea{{inline-size:100%;min-inline-size:0;min-block-size:var(--target);padding:9px 11px;margin-block-start:6px;border:1px solid var(--control);border-radius:var(--radius-control);background:var(--surface);color:var(--ink);font:inherit;accent-color:var(--primary)}}
input::placeholder,textarea::placeholder{{color:var(--muted);opacity:1}}
input[type=file]{{padding:5px;font-size:.875rem}}
input::file-selector-button{{min-block-size:32px;margin-inline-end:8px;border:1px solid var(--control);border-radius:6px;background:var(--soft);color:var(--ink);font:inherit;font-weight:650;cursor:pointer}}
:focus-visible{{outline:3px solid var(--focus);outline-offset:2px}}
[aria-invalid=true]{{border-color:var(--error)}}
.nav{{display:flex;flex-wrap:wrap;justify-content:space-between;gap:10px;margin-block-start:22px;padding-block-start:16px;border-block-start:1px solid var(--edge)}}
.nav button:last-child{{margin-inline-start:auto}}
button,a.sec{{min-block-size:var(--target);min-inline-size:24px;max-inline-size:100%;padding:9px 16px;border:1px solid transparent;border-radius:var(--radius-control);background:var(--primary);color:var(--on-primary);font:650 1rem/1.4 system-ui;cursor:pointer;overflow-wrap:anywhere;white-space:normal}}
button:disabled{{opacity:.65;cursor:wait}}
button.sec,a.sec{{background:var(--soft);color:var(--ink);border-color:var(--control)}}
a.sec{{display:inline-flex;align-items:center;text-decoration:none}}
#linkedin-alert{{margin-block-start:10px}}
.linkedin-roles{{margin-block:2px 1em;padding-inline-start:1.5em;overflow-wrap:anywhere}}
.check{{display:flex;gap:10px;align-items:center;min-block-size:var(--target);cursor:pointer}}
.check input{{inline-size:24px;block-size:24px;min-block-size:0;margin:0;flex:none}}
.check>span{{min-inline-size:0;overflow-wrap:anywhere}}
.ok-box,.role-confirmation{{padding:10px 12px;border-radius:var(--radius-control);border-inline-start:3px solid var(--success);background:var(--success-bg);color:var(--success);overflow-wrap:anywhere}}
.ok-box{{font-size:.875rem;margin-block-end:10px}}
.role-confirmation{{margin-block:12px 0;font-weight:650}}
/* Keep empty live regions mounted so their next update can be announced. */
.message-banner:not(:empty){{margin-block-end:12px;padding:10px 12px;border-inline-start:3px solid currentColor;border-radius:var(--radius-control);font-weight:650;overflow-wrap:anywhere}}
.message-banner[role=status]{{color:var(--accent);background:var(--trust)}}
.message-banner[role=alert]{{color:var(--error);background:var(--error-bg)}}
#btn-publication-target{{margin-block-start:8px}}
#save-result p,#publication-destination{{overflow-wrap:anywhere}}
details{{margin-block-start:14px;border:1px solid var(--edge);border-radius:var(--radius-control);padding:4px 12px 8px;background:var(--soft)}}
summary{{min-block-size:36px;padding-block:6px;font-weight:700;color:var(--accent);cursor:pointer;overflow-wrap:anywhere}}
.grid2{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));column-gap:12px}}
.grid2>div{{display:flex;flex-direction:column;min-inline-size:0}}
.grid2 label{{flex:1;overflow-wrap:anywhere}}
@media (max-width:480px){{.grid2{{grid-template-columns:minmax(0,1fr)}}}}
footer{{margin-block-start:20px;font-size:.825rem;color:var(--muted);text-align:center}}
footer a{{display:inline-flex;min-inline-size:24px;min-block-size:24px;align-items:center}}
#ats-feedback:has([role=status]:empty):has([role=alert]:empty){{display:none}}
.session-bar{{display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin-block:8px;padding:8px 12px;border-radius:var(--radius-control);background:var(--trust);border:1px solid var(--edge)}}
.session-bar .hint{{flex:1 1 12rem;margin:0;color:var(--ink)}}
.a4-preview-bar{{display:flex;flex-wrap:wrap;align-items:center;gap:4px 12px;margin-block:8px 10px}}
.a4-preview-bar .check{{margin:0}}
.a4-preview-bar .hint{{flex:1 0 100%;margin:0}}
.a4-page-count{{margin:0;font-size:.9rem;font-weight:600}}
.a4-page-count:empty{{display:none}}
.ats-sheet{{width:100%;max-width:210mm;margin-inline:auto;padding:clamp(.8rem,4vw,16mm);border:1px solid var(--edge);border-radius:.25rem;background:#fff;color:#111;font:10pt/1.35 Arial,sans-serif;font-variant-ligatures:none;overflow-wrap:anywhere}}
.ats-sheet :is(h2,h3,h4,p,li){{color:#111}}
.ats-sheet h3{{border-bottom:1px solid currentColor;text-transform:uppercase}}
.ats-sheet[data-a4-preview="true"][data-a4-first-label]::before{{content:attr(data-a4-first-label);display:block;margin-block-end:.75rem;padding:.2rem .55rem;border:1px solid #cbd5e1;border-radius:.2rem;background:#f1f5f9;color:#334155;font-size:8.5pt;font-weight:600;letter-spacing:.02em}}
.ats-sheet[data-a4-preview="true"] [data-a4-break-label]::before{{content:attr(data-a4-break-label);display:block;margin-block:1rem .65rem;padding:.25rem .55rem;border-top:2px dashed #64748b;border-bottom:1px solid #cbd5e1;background:#f1f5f9;color:#334155;font-size:8.5pt;font-weight:600;text-transform:none;letter-spacing:.02em;text-align:center}}
.ats-sheet[data-a4-preview="true"] li[data-a4-break-label]::before{{margin-inline-start:-1.3em}}
#ats-print-sheet{{display:none}}
@page {{size:A4;margin:12mm 16mm}}
@media print {{
  body.ats-printing > :not(#ats-print-sheet){{display:none!important}}
  body.ats-printing #ats-print-sheet{{display:block;margin:0;padding:0;border:0;color:#111;background:#fff;font:10pt/1.35 Arial,sans-serif}}
  #ats-print-sheet{{font-variant-ligatures:none}}
  #ats-print-sheet::before,#ats-print-sheet [data-a4-break-label]::before{{display:none!important;content:none!important}}
  #ats-print-sheet :is(h2,h3,h4){{break-after:avoid}}
  #ats-print-sheet li{{break-inside:avoid}}
}}
</style></head>
<body><main><header class="hero"><div class="hero-tools">
<select id="lang-sel" name="lang" form="wiz-form" aria-label="{text('language')}" data-aria-label="language">{lang_options}</select>
<label class="theme-control" for="theme-sel"><span {copy_attrs('theme')}</span>
<select id="theme-sel">
  <option value="auto" {copy_attrs('theme_auto')}</option>
  <option value="light" {copy_attrs('theme_light')}</option>
  <option value="dark" {copy_attrs('theme_dark')}</option>
</select></label></div>
<div class="hero-brand">
<svg class="radar" viewBox="0 0 96 96" aria-hidden="true" focusable="false">
  <circle cx="48" cy="48" r="45" fill="currentColor" opacity=".1"/>
  <g fill="none" stroke="currentColor" stroke-width="1.5" opacity=".65">
    <circle cx="48" cy="48" r="40"/><circle cx="48" cy="48" r="29"/><circle cx="48" cy="48" r="17"/>
    <path d="M8 48h80M48 8v80" stroke-dasharray="2 4"/>
  </g>
  <path d="M48 48V8a40 40 0 0 1 32 16Z" fill="currentColor" opacity=".22"/>
  <path d="M48 48l32-24" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>
  <g fill="currentColor"><circle cx="48" cy="48" r="3"/><circle cx="66" cy="31" r="4"/><circle cx="27" cy="62" r="3"/></g>
</svg><h1 id="ui-title" {copy_attrs('title')}</h1></div>
<div class="trust" role="note"><svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
  <path d="M12 3 4 6v5c0 5 3.4 8.6 8 10 4.6-1.4 8-5 8-10V6l-8-3Zm-3 9 2 2 4-4" fill="none"
        stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
</svg><span id="ui-warn" {copy_attrs('profile_privacy')}</span></div></header>
<div class="card"><div id="progress"><div class="prog-meta"><span id="step-label">{step_text}</span>
<div class="step-markers" aria-hidden="true"><span>1</span><span>2</span><span>3</span></div>
<span id="pct-label">{pct_text}</span></div>
<div class="prog-wrap" role="progressbar" id="pbar" aria-label="{text('progress')}" data-aria-label="progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="33" aria-valuetext="{step_text}, {pct_text}"><div class="prog-bar" id="pfill"></div></div></div>
<div id="live-msg" class="message-banner" role="status" aria-atomic="true"></div>
<div id="error-msg" class="message-banner" role="alert" aria-atomic="true"></div>
<form method="POST" action="/" enctype="multipart/form-data" id="wiz-form" novalidate>
<fieldset id="step-1"><legend id="leg-1" tabindex="-1" {copy_attrs('s1')}</legend>
<div id="prior-resume" class="ok-box" {'' if has_cv else 'hidden'} {copy_attrs('prior_resume')}</div>
<label for="cv_file" id="lbl-cv">{text('cv_opt' if has_cv else 'cv')}</label><span class="hint" id="h-cv" {copy_attrs('h_cv')}</span>
<input type="file" id="cv_file" name="cv_file" accept=".pdf" aria-describedby="h-cv" {'' if has_cv else 'required'}>
<label for="growth_file" id="lbl-gr" {copy_attrs('gr')}</label><span class="hint" id="h-gr" {copy_attrs('h_gr')}</span>
<input type="file" id="growth_file" name="growth_file" accept=".pdf,.md,.txt" aria-describedby="h-gr">
<p><button type="button" class="sec" id="btn-offline-review" disabled {copy_attrs('review_uploads')}></button></p>
<div id="offline-review-box" hidden>
  <p class="hint" id="offline-review-help" {copy_attrs('review_help')}></p>
  <div hidden><label for="review-cv_file" {copy_attrs('review_cv')}></label>
    <textarea id="review-cv_file" rows="8" maxlength="{RESUME_MAX_CHARS}" spellcheck="false"
              aria-describedby="offline-review-help"></textarea></div>
  <div hidden><label for="review-growth_file" {copy_attrs('review_growth')}></label>
    <textarea id="review-growth_file" rows="8" maxlength="{RESUME_MAX_CHARS}" spellcheck="false"
              aria-describedby="offline-review-help"></textarea></div>
</div>
<details><summary {copy_attrs('connections_heading')}</summary>
<p id="connections-hint" class="hint" {copy_attrs('connections_intro')}</p>
<ol class="hint"><li {copy_attrs('connections_step1')}</li><li {copy_attrs('connections_step2')}</li><li {copy_attrs('connections_step3')}</li></ol></details>
<label for="connections_file" {copy_attrs('connections_label')}</label><input type="file" id="connections_file" name="connections_file" accept=".csv">
<details id="ats-panel"><summary {copy_attrs('ats_title')}></summary>
<label for="ats-resume" {copy_attrs('ats_resume')}></label>
<textarea id="ats-resume" rows="5" maxlength="{RESUME_MAX_CHARS}"></textarea>
<label for="ats-job" {copy_attrs('ats_job')}></label>
<textarea id="ats-job" rows="5" maxlength="{RESUME_MAX_CHARS}"></textarea>
<details><summary {copy_attrs('ats_contact_title')}></summary>
<p id="ats-contact-help" {copy_attrs('ats_contact_help')}></p>
<label for="ats-contact" {copy_attrs('ats_contact_title')}></label>
<textarea id="ats-contact" rows="3" maxlength="1500" aria-describedby="ats-contact-help"></textarea></details>
<p><button type="button" id="ats-analyze" {copy_attrs('ats_analyze')}></button></p>
<div id="ats-result" hidden>
<h2 {copy_attrs('ats_matched')}></h2><p id="ats-matched"></p>
<h2 {copy_attrs('ats_gaps')}></h2><p id="ats-gaps"></p>
<label for="ats-prompt" {copy_attrs('ats_prompt')}></label>
<textarea id="ats-prompt" rows="6" readonly></textarea>
<label class="check"><input id="ats-review" type="checkbox"><span {copy_attrs('ats_review')}></span></label>
<label for="ats-key" {copy_attrs('quick_key')}></label>
<input type="password" id="ats-key" autocomplete="off">
<div id="ats-session-bar" class="session-bar" hidden>
  <span class="hint" {copy_attrs('session_key_gemini')}</span>
  <button type="button" class="sec" id="ats-clear-key" {copy_attrs('clear_gemini_key')}></button>
</div>
<p><button type="button" id="ats-tailor" {copy_attrs('ats_tailor')}></button></p>
<div id="ats-feedback" class="status-banner" data-tone="info"><span role="status"></span><span role="alert"></span></div>
<div class="a4-preview-bar" id="ats-a4-bar">
  <label class="check"><input id="ats-a4-toggle" type="checkbox" checked aria-describedby="ats-a4-help"><span {copy_attrs('ats_a4_preview')}</span></label>
  <p class="a4-page-count" id="ats-a4-count" role="status" aria-live="polite"></p>
  <p class="hint" id="ats-a4-help" {copy_attrs('ats_a4_help')}</p>
</div>
<article id="ats-sheet" class="ats-sheet" data-a4-preview="true"></article>
<p><button type="button" id="ats-print" {copy_attrs('ats_print')}></button></p>
<p><button type="button" id="ats-download" {copy_attrs('ats_download')}></button></p>
</div><p id="ats-status" role="status"></p></details>
<details><summary {copy_attrs('opt_heading')}</summary>
<p class="hint" {copy_attrs('opt_intro')}</p>
<label class="check" for="preview_gemini_opt_in"><input type="checkbox" id="preview_gemini_opt_in"><span {copy_attrs('preview_consent')}</span></label>
<label for="quick_gemini_key" {copy_attrs('quick_key')}</label>
<span class="hint" id="quick-key-hint"><a href="{ai_url}" target="_blank" rel="noopener" {copy_attrs('quick_key_hint')}</a></span>
<input id="quick_gemini_key" type="password" data-placeholder="key_placeholder" placeholder="{text('key_placeholder')}" spellcheck="false" aria-describedby="quick-key-hint">
<div id="quick-gemini-session" class="session-bar" hidden>
  <span class="hint" {copy_attrs('session_key_gemini')}</span>
  <button type="button" class="sec" id="quick-clear-gemini" {copy_attrs('clear_gemini_key')}></button>
</div>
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
<select id="freq" name="freq" aria-describedby="schedule-help">{freq_options}</select>
<p class="hint" id="schedule-help" {copy_attrs('schedule_help')}</p>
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
<button type="button" class="sec" id="btn-suggest-titles"
        aria-controls="adjacent-titles" {copy_attrs('suggest_titles')}></button>
<div id="adjacent-titles"></div>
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
<div id="notify-session-bar" class="session-bar" hidden>
  <span class="hint" {copy_attrs('session_key_notify')}</span>
  <button type="button" class="sec" id="clear-notify-keys" {copy_attrs('clear_notify_keys')}></button>
</div>
<label class="check" for="gemini_opt_in"><input type="checkbox" id="gemini_opt_in" name="{GEMINI_OPT_IN_FIELD}" value="1" {'checked' if gem_active else ''} aria-describedby="h-gem"><span id="lbl-gem-consent" {copy_attrs('gem_consent')}</span></label>
<label for="gemini_key" id="lbl-gem" {copy_attrs('gem')}</label>
<span class="hint" id="h-gem" {copy_attrs('h_gem')}</span>
<input id="gemini_key" name="gemini_key" type="password" data-placeholder="key_placeholder" placeholder="{text('key_placeholder')}" spellcheck="false" aria-describedby="h-gem gemini-key-carried" autocomplete="off">
<p class="hint" id="gemini-key-carried" hidden {copy_attrs('gemini_key_carried')}></p>
<div id="step3-gemini-session" class="session-bar" hidden>
  <span class="hint" {copy_attrs('session_key_gemini')}</span>
  <button type="button" class="sec" id="step3-clear-gemini" {copy_attrs('clear_gemini_key')}></button>
</div>
<label for="github_pat" id="lbl-pat" {copy_attrs('pat_label')}</label>
<span class="hint" id="h-pat" {copy_attrs('pat_hint')}</span>
<input id="github_pat" name="github_pat" type="password" autocomplete="off" spellcheck="false" aria-describedby="h-pat">
<div id="github-session-bar" class="session-bar" hidden>
  <span class="hint" {copy_attrs('session_key_github')}</span>
  <button type="button" class="sec" id="clear-github-pat" {copy_attrs('clear_github_token')}></button>
</div>
<p class="hint" id="publication-help" {copy_attrs('publication_help')}></p>
<label for="github_repository" {copy_attrs('publication_repository_input')}></label>
<input id="github_repository" maxlength="164" autocomplete="off" spellcheck="false" aria-describedby="publication-help repository-preview">
<p class="hint" id="repository-preview" role="status" hidden></p>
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
</form><section id="save-result" hidden><h2 id="save-heading" tabindex="-1">{html.escape(WIZARD_UI_STRINGS.get(detected_locale, WIZARD_UI_STRINGS['en-US'])['saved'])}</h2>
<div id="linkedin-alert-saved" hidden>
  <p class="hint" id="linkedin-alert-hint-saved" {copy_attrs('linkedin_alert_hint')}></p>
  <div><strong id="linkedin-alert-roles-label-saved" {copy_attrs('linkedin_alert_roles_label')}></strong></div>
  <ul class="linkedin-roles" id="linkedin-alert-roles-saved" aria-labelledby="linkedin-alert-roles-label-saved"></ul>
  <a id="linkedin-alert-link-saved" target="_blank" rel="noopener noreferrer"
     aria-describedby="linkedin-alert-hint-saved linkedin-alert-roles-label-saved linkedin-alert-roles-saved"
     {copy_attrs('linkedin_alert_link')}></a>
</div></section></div>
<footer><span id="ui-credits" {copy_attrs('credits')}</span> (<a href="{cc_url}" target="_blank" rel="noopener" {copy_attrs('license')}</a>)</footer></main>{js_ready}</body></html>"""  # noqa: S608  # nosec B608


def _upload_payload(part: MIMEPart) -> bytes:
    # With decode=True, the email API returns bytes for leaf parts and None for multipart parts.
    return cast(bytes | None, part.get_payload(decode=True)) or b""


def parse_publication_repository(value: str) -> str:
    """Normalize a GitHub clone or repository URL without resolving it over the network."""
    value = value.strip()
    url = re.fullmatch(r"https://github\.com/([^/]+/[^/]+)/?", value, re.IGNORECASE | re.ASCII)
    name = re.sub(r"\.git$", "", url[1], flags=re.IGNORECASE) if url else value
    if (not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?/[a-z0-9_.-]{1,100}", name,
                         re.IGNORECASE | re.ASCII)
            or name.split("/")[1] in (".", "..")
            or name.lower() == "alexandrepezzini/ai-job-radar-template"):
        return ""
    return name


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

    _publication_fields = frozenset({"github_pat", "github_repository", "publish_profile", "publication_repo",
                                     "publication_branch", "run_now"})

    def _post(self) -> None:
        if not _authorized(self):
            self._deny(as_json=True)
            return
        ui = WIZARD_UI_STRINGS[self.request_locale]
        lookup = self.path == "/publication-target"
        if not lookup and self.path not in (
            "/ats-optimize", "/suggest-titles",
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
        limit = 4096 if lookup else (512 * 1024 if self.path == "/ats-optimize" else 16 * 1024 * 1024)
        if len(digits) > 8 or int(digits) > limit:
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
                if lookup and (fname or name not in ("github_pat", "github_repository", "lang")):
                    self._json_error(400, ui["request_failed"])
                    return
                if self.path == "/ats-optimize" and name.startswith("ats_") and (fname or name in fields):
                    self._json_error(400, ui["request_failed"])
                    return
                if name in self._publication_fields and (fname or name in fields):
                    self._json_error(400, ui["request_failed"])
                    return
                if name in _REVIEW_FIELDS:
                    if fname or name in fields or self.path != "/":
                        self._json_error(400, ui["request_failed"])
                        return
                    try:
                        # Browser text fields are UTF-8 even without a MIME charset.
                        fields[name] = _upload_payload(part).decode("utf-8")
                    except UnicodeError:
                        self._json_error(400, ui["request_failed"])
                        return
                elif fname:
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
                self._publication_target(server, fields.get("github_pat", ""), fields.get("github_repository", ""))
            return
        if not self._supported_locale(fields.get("lang")):
            self.request_locale = self._supported_locale(_read_saved_profile().get("language")) or self.request_locale
        if self.path == "/ats-optimize":
            self._ats_optimize(fields)
        elif self.path == "/apply-optimized-resume":
            with server.mutation_lock:
                self._apply_preview(server)
        elif self.path == "/preview-roles":
            self._preview_roles(server, files)
        elif self.path == "/suggest-titles":
            self._suggest_titles(fields.get("titles", ""), files)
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

    def _ats_optimize(self, fields: dict[str, str]) -> None:
        analysis = analyze_ats(fields.get("ats_resume", ""), fields.get("ats_job", ""), fields.get("ats_contact", ""))
        prompt = ats_prompt(analysis)
        unverified_numbers: list[str] = []
        if fields.get("ats_confirm") == "1":
            key = fields.get("ats_key", "").strip()
            if not key or not prompt or fields.get("ats_review") != hashlib.sha256(prompt.encode()).hexdigest():
                self._json_error(400, WIZARD_UI_STRINGS[self.request_locale]["request_failed"])
                return
            try:
                tailored, unverified_numbers = tailor_ats_with_gemini(
                    prompt, key, source_resume=analysis["redacted_resume"],
                )
            except GeminiRequestError as exc:
                self._json_error(502, _gemini_error_message(exc, optimizer_strings(self.request_locale)))
                return
            header = analysis["contact"]
            analysis["markdown"] = "\n\n".join(part for part in (header, tailored) if part) + "\n"
        self._json_response(200, {
            "prompt": prompt, "review": hashlib.sha256(prompt.encode()).hexdigest() if prompt else "",
            "contact": analysis["contact"],
            "markdown": analysis["markdown"], "gaps": analysis["gaps"], "matched": analysis["matched"],
            "counts": [analysis["headings"], analysis["dated_lines"], analysis["measurable_bullets"]],
            "hazards": analysis["parser_hazards"],
            "unverified_numbers": unverified_numbers,
        })

    @staticmethod
    def _publication_binding(server: SetupServer, token: str) -> str:
        return hmac.digest(server.setup_token.encode(), token.encode(), "sha256").hex()

    def _publication_target(self, server: SetupServer, token: str, repository: str) -> None:
        server.publication_target = None
        name = parse_publication_repository(repository)
        if repository and not name:
            self._json_error(400, WIZARD_UI_STRINGS[self.request_locale]["publication_repository_invalid"])
            return
        target = get_private_publication_target(token) if token else None
        if target is None or (name and target[0].lower() != name.lower()):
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

    def _preview_roles(self, server: SetupServer, files: SetupUploads) -> None:
        try:
            saved = "" if "cv_file" in files else read_saved_resume("sanitized_resume.md")
            parts = _profile_upload_parts(files)
            roles = extract_recent_roles(_combine_profile_uploads(parts, sanitize_pii(saved)))
            conns = parse_linkedin_connections_csv(*files["connections_file"]) if "connections_file" in files else {}
        except ValueError:
            self._json_error(400, WIZARD_UI_STRINGS[self.request_locale]["upload_failed"])
            return
        summary = WIZARD_UI_STRINGS[self.request_locale]["processed"]
        self._json_response(200, {
            # Plain text for textarea.value, not HTML. Save re-applies the storage escaping.
            "roles": roles, "summary": summary, "company_count": len(conns),
            "reviews": {name: html.unescape(text) for name, text in parts.items()},
            "review_id": _offline_review_id(server, files, saved) if parts else "",
        })

    def _suggest_titles(self, current: str, files: SetupUploads) -> None:
        ui = WIZARD_UI_STRINGS[self.request_locale]
        if len(current) > 4000 or files.keys() - {"cv_file", "growth_file"}:
            self._json_error(400, ui["role_search_error"])
            return
        try:
            skills = infer_experience_and_skills(_read_profile_uploads(files))
        except ValueError:
            self._json_error(400, ui["upload_failed"])
            return
        self._json_response(200, {"titles": suggest_adjacent_titles(skills, current.split(","))})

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

    def _save(self, server: SetupServer, fields: dict[str, str], files: SetupUploads) -> None:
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
            if _REVIEW_FIELDS.intersection(fields):
                saved = "" if "cv_file" in files else read_saved_resume("sanitized_resume.md")
                edits = {name: fields[f"review_{name}"] for name in _REVIEW_UPLOADS if f"review_{name}" in fields}
                receipt = fields.get("review_id", "")
                if (not edits or edits.keys() - files.keys()
                        or not _token_matches(receipt, _offline_review_id(server, files, saved))):
                    self._json_error(409, ui["review_stale"])
                    return
                full = _combine_profile_uploads(_profile_upload_parts(files, edits), saved)
            else:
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
