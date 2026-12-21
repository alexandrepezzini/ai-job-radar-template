# ATS optimizer threat assessment

| Asset and flow | Abuse case | Mitigation and regression |
| --- | --- | --- |
| Free-form résumé and job prose → optional Gemini request | Unrecognized PII or embedded instructions leave the device | Apply local redaction. Show the exact escaped prompt and require explicit review. Place each source inside its own `<untrusted_data>` block. Test known synthetic contact markers and malicious delimiters. |
| Gemini response → résumé export preview | Unverified metrics, leaked PII, API key echo, or markup enters the export | Validate structured `{tailored_resume, missing_gaps}` with `missing_gaps == []`, `<= 32,000` chars, zero key reflection, control/pagination stripping, post-response PII redaction, and `numbersToVerify` warnings. Render via text nodes only under strict CSP. |
| Private snapshot → browser optimizer | Referral details or tokens enter the job handoff | Transfer only title, company, and a bounded excerpt from a fixed job vocabulary in same-tab session storage. Remove the handoff key on load. |
| Session credentials across pages | Credentials leak across browser sessions or into another repository | Store keys strictly in same-origin, same-tab `sessionStorage` (never `localStorage` or URLs) with explicit Clear buttons on every page. Clear GitHub tokens automatically whenever the target repository changes. |
| Uploads and contact details → local export | Malicious PDFs, pagination clutter, unexpected markup, or sticky contact state | Use the bounded PDF worker with standalone pagination filtering. Render via text nodes and form values under strict CSP. Clear volatile résumé/contact inputs on pagehide, keep requests bounded, and persist only an explicitly downloaded export. |
| Wizard → Gemini | Cross-site calls or credential-bearing redirects | Require the setup token and origin checks. Use Gemini-only DNS-pinned HTTPS with redirects disabled and localized fixed-reason error handling. Discovery and generation share a budget. |

### Posting links
A pasted URL can carry credentials or instructions. Strip links locally before keyword extraction and prompt review. Reject link-only input without navigation, logging, persistence or network access. Regression cases include credentials and query tokens in mixed text.

### Company context
Untrusted names can imply a false employer or attempt URL/markup injection. Use exact aliases and advisory language only. Reuse verified HTTPS reviews without query parameters, automatic requests or additional data storage; reject mismatched and query-bearing Glassdoor links in the viewer. For disclosed companies without a verified Glassdoor profile, emit only a fixed-origin `https://www.google.com/search` link with control-stripped, length-bounded (≤ 120 chars), percent-encoded query text (`target="_blank"`, `rel="noopener noreferrer"`), and omit it for `undisclosed_staffing` or blank names.

### Interview preparation
Local redaction alone can miss identifiers. Only approved skill, role, level, locale and persona codes enter the reviewed Gemini prompt. No free-form source, employer, contact fields or links. The provider can infer skill interests. Use the existing bounded client and key handling, require fresh consent, reject unsupported skills, markup and reflected keys. Keep output in memory, never merge it into exports. Test tag injection, stale responses and malformed answers offline.

### Batched weekly audit and rate-limit circuit breaker
Staggered weekly audit batches (`state/audit_staging.json`) cross Actions runs via Git state. Persist only compact aggregate counters and bounded near-miss/candidate metadata — never raw HTML, full descriptions, or PII — via atomic `.tmp` + `os.replace` with `.quarantine` recovery and fail-closed `private_export=true` enforcement in `scripts/commit_state.sh`. Prevent double finalization via `finalized_at` and surface missing or time-capped slices via explicit `DEGRADED m/4` banners. Guard against intermittent `429 -> 200 -> 429` hangs with a cumulative per-host breaker (`MAX_TOTAL_429_PER_HOST = 10`) that never resets on `HTTP 200` and explicit wall-clock caps on `fetch_linkedin` and batch collection.

### Interactive interview simulator
Multi-turn candidate chat introduces prompt-injection, transcript-leakage, quota-burn, and misleading-authority risks. Enforce a deterministic client/CLI state machine (`recruiter` 3–6 turns, `technical` 6–10 turns, hard cap 16 turns + 1 scorecard call, 2,000 chars/reply), wrap every candidate reply in `<untrusted_data>` with fixed `system_instruction` separation, validate strict JSON schemas rejecting HTML markup, URLs, and API key reflection, and compute overall BARS scores deterministically in code. Keep BYOK keys in tab-scoped `sessionStorage` with Clear, keep transcripts strictly in volatile memory (wiped on `pagehide` and input changes, never written to `localStorage` or résumé exports), render chat messages via text nodes only under strict CSP, and gate turn 1 + final BARS scorecard with a localized unofficial-simulation disclaimer.


