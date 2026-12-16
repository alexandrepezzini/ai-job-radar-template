# ADR-005 — Bounded recursive company and career page discovery

| Field | Value |
| --- | --- |
| Status | Accepted |
| Track | Trunk |
| Record type | Retroactive, append-only |
| Recorded | 2026-12-11 UTC |
| Implementation | [PR #68](https://github.com/alexandrepezzini/ai-job-radar-template/pull/68), merged to `main` at `85d86d3` |

## Context

A fixed ATS watchlist misses companies with referral potential and companies that publish openings on their own sites. The weekly audit can expand the watchlist from prior knowledge. The expansion needs explicit limits on outbound traffic, personal data exposure, and long-term scan capacity.

## Decision

- Use unmonitored company names from aggregate `network_connections` counts as seeds. Sample up to five monitored companies for alike-company discovery. With a configured key and explicit saved consent, Gemini receives sanitized monitored company names inside `<untrusted_data>` and can return up to eight peer names in JSON. Bounded Bing RSS queries provide a deterministic fallback and complement. Personal contact records and counts stay out of these requests.
- Test at most eight distinct new candidate companies per weekly audit. Probe normalized company slugs on Greenhouse, Lever, and Ashby first, and promote boards with verified listings. If a candidate has no verified board, use search results to identify a brand-matching official domain and check its career or jobs page or root.
- Require pinned HTTPS, per-request host restrictions, robots rules, and a valid Schema.org `JobPosting` in JSON-LD to promote a direct page. Reject aggregators, social networks, unsafe destinations, and pages consisting only of ordinary links. The extractor handles individual objects, top-level lists, and `@graph`.
- Share a budget of 150 active companies across supported ATS boards and discovered direct career pages. Reserve a slot for each paused direct page so it can resume within the budget. Persist validated direct-page entries atomically to `state/discovered_career_pages.json` in the private repository.
- Fetch active direct pages through the daily monitor's existing source executor. The weekly audit owns scan outcomes. After three consecutive weekly scans with no relevant matches or a fetch or parse failure, pause the page for seven days. A positive weekly result clears the streak. At the first scan after the cooldown, begin a fresh streak. Record ATS promotions, JSON-LD promotions, and newly paused pages in the weekly Markdown and JSON reports.

## Consequences

Validated direct pages can contribute jobs to the existing eligibility and matching pipeline without changing its formula. The official-domain check and JSON-LD requirement can miss legitimate companies that use alternate domains, JavaScript-only listings, or unstructured career pages. A paused entry consumes a slot during cooldown. Removing an entry stops scheduling that page. Prior registry contents remain in Git history.

Synthetic offline regressions cover the candidate and active-company limits, structured extraction and plain-link rejection, disallowed destinations, company-only queries, cooldown, and state persistence.

## Amendments

- **2026-12-15:** Extended by [ADR-009](ADR-009-staggered-batches-catalog-and-self-healing.md). The static public company catalog (`state/company_catalog.json`), staggered 6-batch ingest (`job_ingest_batches.yml`), and self-healing relocation (`board_health.py`) operate alongside ADR-005 while preserving the 150-company dynamic weekly discovery budget (`MAX_ACTIVE_COMPANIES`) and `promote_companies` limits unchanged.
