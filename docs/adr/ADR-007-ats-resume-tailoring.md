# ADR-007 — Evidence-grounded ATS résumé tailoring

## Decision

Use deterministic local analysis on the browser, wizard, and CLI. Treat missing job vocabulary as manual-review gaps. Apply best-effort PII redaction to the résumé and job text and escape delimiters before embedding each in an untrusted-data block. Show the exact prompt and require explicit review confirmation before Gemini communication. The local wizard verifies a digest of the prompt it recomputes from the submitted inputs.

Gemini returns zero-based line indices. Use exact matches to prioritize existing bullets within each consecutive group, preserving the source claims and employment boundaries. Readable source text remains available when Gemini fails or proposes unusable evidence.

The browser contact editor is volatile and cleared on pagehide. The local wizard computes the export during the request and releases server-side request data afterward. Markdown exports contain the user's contact information by design. The browser uses its existing bounded PDF extraction worker and browser print dialog. The CLI takes text or Markdown.

Private match snapshots may include an optional bounded excerpt formed exclusively from fixed job terms found in the description. Older snapshots work with an empty excerpt. The viewer transfers only title, company, and excerpt through a one-shot session key. Users can paste more job context locally.
