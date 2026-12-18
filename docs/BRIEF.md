# ATS résumé optimizer

Analyze résumé structure and compare source vocabulary with a target posting in the browser suite, local setup wizard, or Python CLI. Diagnostics cover recognized headings, employment date ranges, measurable bullets, and common extraction hazards. Missing terms stay in manual review. Keyword overlap is a heuristic.

Optional Gemini tailoring uses an explicitly reviewed prompt. The model returns line indices. The optimizer reorders only existing bullets within their original group. Browser exports keep the editable contact header in volatile memory and offer Markdown and browser printing. The local wizard and CLI export Markdown.

Paste posting text in Tailor Resume or provide it via --job-file. A URL alone prompts manual copying because remote posting hosts are outside the browser connection policy. No retrieval is attempted. Use --locale for CLI guidance.

Company context identifies the listed organization. Staffing and placeholder names can hide the end employer. A verified Glassdoor link opens only on request and may describe an intermediary. The destination can observe visits. Disclosure never changes rank or eligibility.

After analysis open Interview preparation, select a persona and review the exact request before consenting. The coach uses recognized job skills and their overlap with résumé evidence. Questions are practice suggestions. They do not predict hiring decisions. On the CLI use --job-file posting.txt --coach tech_recruiter or --coach technical_interviewer with --locale en-US, pt-BR or es-MX. Set GEMINI_API_KEY locally. Consent is per request.
