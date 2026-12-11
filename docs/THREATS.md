# ATS optimizer threat assessment

| Asset and flow | Abuse case | Mitigation and regression |
| --- | --- | --- |
| Free-form résumé and job prose → optional Gemini request | Unrecognized PII or embedded instructions leave the device | Apply local redaction. Show the exact escaped prompt and require explicit review. Place each source inside its own `<untrusted_data>` block. Test known synthetic contact markers and malicious delimiters. |
| Gemini response → résumé download | Generated skills, titles, dates, or metrics replace candidate evidence | Accept integer line indices only. Reorder exact source bullets within the same group. Test that missing job terms remain outside the export. |
| Private snapshot → browser optimizer | Referral details or tokens enter the job handoff | Transfer only title, company, and a bounded excerpt from a fixed job vocabulary in same-tab session storage. Remove the key on load. |
| Uploads and contact details → local export | Malicious PDFs, unexpected markup, or sticky sensitive state | Use the bounded PDF worker. Render via text nodes and form values under strict CSP. Clear browser state on pagehide, keep requests bounded, and persist only an explicitly downloaded export. |
| Wizard → Gemini | Cross-site calls or credential-bearing redirects | Require the setup token and origin checks. Use Gemini-only DNS-pinned HTTPS with redirects disabled. Discovery and generation share a budget. |
