# ADR-009: Staggered 6-Batch Ingest, Verified Public Catalog & Self-Healing Relocation

- **Status:** Accepted (`2026-12-15`)
- **Track:** Trunk · **Door:** additive workflow & state extensions (`schema_version: 1` preserved)
- **Supersedes / Extends:** Amends [ADR-005](ADR-005-recursive-career-discovery.md) (dynamic discovery budget stays 150 active entries while static public catalog scales separately)

## Context & Engineering Criteria
An empirical audit of static ATS boards showed significant silent drift (`404`/timeout or empty `0`-job responses) across legacy watchlists and missed major software outsourcing and Big Tech employers. Expanding coverage to **500+ public ATS/career portals** inside a privacy-preserving, free-tier GitHub Actions repository requires preserving every security and matching invariant:

1. **Private-Repository Fail-Closed Boundaries:** `enforce_private_actions_guard()` and `scripts/commit_state.sh`'s `private_export=true` gate must execute before reading or persisting private profile state, staged matches (`state/batch_staging.json`), or dashboard snapshots (`data/latest_matches.json`, `data/latest_audit.json`).
2. **Outbound HTTPS & Pinned DNS Policy:** All HTTP fetches and self-healing probes must flow through `DirectHTTPSClient`, `https_target`, and scoped `host_policy` (`allow_redirects=False` or `same_origin=True`) with DNS pinning and per-host `429`/`999` circuit breakers.
3. **Workflow Schedule & Setup Wizard Contract Stability:** Existing browser setup, CLI wizard, and ChatOps automations expect `.github/workflows/job_monitor.yml` to own a single `- cron:` line (default `17 12 * * *`) and `.github/workflows/weekly_audit.yml` to keep `30 11 * * 0`. Placing the 6 staggered background ingest crons in a dedicated `.github/workflows/job_ingest_batches.yml` preserves 100% backward compatibility.
4. **Zero Personal Data in Public Template:** `state/company_catalog.json`, `docs/FAANG_AND_BIGTECH_ALERTS.md`, and code contain strictly public company portals (`top_it`, `cyber`, `outsourcing`, `faang`), zero individual emails, and zero contact names.
5. **Formula Lock & Snapshot Schema v1:** `evaluate_job_fit` (`70/30` weights, floor `4.0`, fallback `0.35`, lexical multiplier `1.8`, `40%` threshold) and `matches_export.py` `schema_version: 1` remain unchanged.

## Decision
1. **Verified Public Catalog ([`company_catalog.py`](../../company_catalog.py) & `state/company_catalog.json`):** Stores live-verified public company boards (`status: "active" | "quarantined"`), merges `config.py` / `state/ats_registry.json` fallbacks via `load_unified_entries`, slices deterministically into `1..N` stratified batches (`slice_entries_for_batch`), and tracks passive health (`429`/`999` never increments `consecutive_failures`).
2. **15 Pinned ATS & Direct Adapters ([`ats_adapters.py`](../../ats_adapters.py)):** Supports `greenhouse`, `greenhouse_eu`, `ashby`, `lever`, `lever_eu`, `smartrecruiters`, `workable`, `recruitee`, `inhire`, `workday` (CXS JSON with `Origin`/`Referer` + detail fetch), `deel_careers`, `sigma_sitemap` (safe regex `<loc>` XML parsing), `amazon_jobs` (region-mapped JSON API), `atlassian_careers`, and `json_ld` (`robots.txt` + pinned HTTPS).
3. **Staggered 6-Batch Ingest + Consolidated Dispatch ([`batch_staging.py`](../../batch_staging.py), `.github/workflows/job_ingest_batches.yml`, `.github/workflows/job_monitor.yml`):**
   - `job_ingest_batches.yml` triggers `--mode ingest --batch 1/6..6/6` across UTC `00:17`, `03:17`, `06:17`, `09:17`, `10:47`, `11:47` (`MAX_INGEST_SECONDS = 360`), atomically staging compact post-filter candidates (`description_excerpt` via `matches_export.job_description_excerpt`) into `state/batch_staging.json` with idempotent batch-key overwrite.
   - `job_monitor.yml` runs `--mode dispatch-or-full` on its configured cron (default `17 12 * * *`), delivering a single consolidated Telegram/email notification (and `partial_batch_coverage` notice if `< 6/6` batches ran), enforcing double-dispatch no-op, and updating `seen_jobs.json` + `data/latest_matches.json`.
4. **Fail-Closed Reachability & Self-Healing Relocation ([`board_health.py`](../../board_health.py) & [`weekly_audit.py`](../../weekly_audit.py)):**
   - Thresholds (`404`/`410`×2 or `200+0 jobs`×5) set `needs_relocation=True`; `429`/`999` leaves boards active (`rate_limited`).
   - Weekly audits (and `--mode health`) re-probe, attempt cross-ATS slug relocation (Stage A), inspect official company career domains & Bing RSS under public-HTTPS, `robots.txt`, placeholder-slug, and brand-match guards (Stage B), promote only verified `200 & jobs > 0` portals, or quarantine unrecoverable boards for 30 days.
5. **Hybrid Big Tech & WAF Coverage ([docs/FAANG_AND_BIGTECH_ALERTS.md](../FAANG_AND_BIGTECH_ALERTS.md)):** Direct public JSON feeds (`Amazon Jobs`, `Atlassian Careers`, Workday feeds) plus user-configurable LinkedIn Job Alert query templates for WAF/SPA-gated portals (`Google`, `Meta`, `Apple`, `Microsoft`, `Netflix`).

## Threat & Privacy Boundary Summary
- **Assets:** Private profile (`user_profile.json`, `sanitized_resume.md`), `seen_jobs.json`, `state/batch_staging.json`, `data/latest_matches.json`, GitHub/Telegram/Gmail tokens.
- **Abuse Cases & Mitigations:**
  - *SSRF / malicious redirect on relocation:* Mitigated by `DirectHTTPSClient`, `https_target`, strict `host_policy`, `allow_redirects=False` / `same_origin=True`, placeholder slug blocklist, and normalized brand-match validation.
  - *Cross-tenant hijack on shared ATS:* Require normalized company brand match when accepting unverified slugs outside official domains.
  - *False quarantine on HTTP `429`:* `429`/`999` triggers per-host circuit breaker without touching failure counts or quarantine state.
  - *Public repo private-data leak:* `enforce_private_actions_guard()` runs before all batch/dispatch/health file reads/writes; `scripts/commit_state.sh` enforces `private_export=true` on `state/batch_staging.json`.
- **Negative Regressions Covered Offline:** `test_batches_catalog_self_healing.py` verifies `429` circuit breaking, `429` quarantine immunity, SSRF/placeholder/brand-mismatch rejections, fail-closed `enforce_private_actions_guard()` across all CLI entrypoints, corrupt staging `.quarantine`, double-dispatch idempotency, localized `en-US`/`pt-BR`/`es-MX` parity, and workflow YAML contracts.
