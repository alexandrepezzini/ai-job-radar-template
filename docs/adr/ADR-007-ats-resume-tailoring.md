# ADR-007 — Evidence-grounded ATS résumé tailoring

## Decision

Use deterministic local analysis on the browser, wizard, and CLI. Treat missing job vocabulary as manual-review gaps. Apply best-effort PII redaction to the résumé and job text and escape delimiters before embedding each in an untrusted-data block. Show the exact prompt and require explicit review confirmation before Gemini communication. The local wizard verifies a digest of the prompt it recomputes from the submitted inputs.

Gemini returns zero-based line indices. Use exact matches to prioritize existing bullets within each consecutive group, preserving the source claims and employment boundaries. Readable source text remains available when Gemini fails or proposes unusable evidence.

The browser contact editor is volatile and cleared on pagehide. The local wizard computes the export during the request and releases server-side request data afterward. Markdown exports contain the user's contact information by design. The browser uses its existing bounded PDF extraction worker and browser print dialog. The CLI takes text or Markdown.

Private match snapshots may include an optional bounded excerpt formed exclusively from fixed job terms found in the description. Older snapshots work with an empty excerpt. The viewer transfers only title, company, and excerpt through a one-shot session key. Users can paste more job context locally.

## Amendment (2026-12-17)

- **Grounded direct ATS tailoring in Export Preview:** Live ATS tailoring across the standalone optimizer (`docs/ats-optimizer.mjs`), Profile Builder studio (`docs/profile-gemini.mjs`), local wizard (`web_setup.py`), and CLI (`resume_optimizer.py`) now requests structured JSON `{tailored_resume, missing_gaps}` with `missing_gaps` strictly required to be empty (`[]`). Responses are validated for exact keys, bounded length (`<= 32,000` chars), zero API-key reflection, stripped control/pagination artifacts, re-redacted for PII, and checked with `numbersToVerify` / `numbers_to_verify` to surface a visible warning whenever new literal numeric tokens appear. The tailored Markdown renders directly into Export Preview with the local contact header restored, while legacy index-reordering helpers remain exported for backward compatibility.
- **Standalone PDF pagination stripping:** Both the browser PDF worker (`docs/pdf-extract-worker.mjs`) and Python extraction (`core_setup.py`)—plus ATS analysis/rendering—strip standalone pagination footer lines (such as `Page 1 of 5`, `Página 2 de 5`, `Pág. 1/5`, `1 of 5`, `- 2 -`) while preserving substantive lines that mention page counts in prose.
- **Same-tab `sessionStorage` credential persistence with Clear controls:** Provided credentials (Gemini API key, GitHub token, and notification credentials) are stored exclusively in same-origin, same-tab `sessionStorage` via `docs/session-keys.mjs` (and matching logic in `web_setup.py`), never `localStorage`, so users can reuse keys across pages in the same tab until they click an explicit Clear button or close the tab. Changing the target repository continues to clear any previously stored GitHub token so a token is never sent to a different repository implicitly.

