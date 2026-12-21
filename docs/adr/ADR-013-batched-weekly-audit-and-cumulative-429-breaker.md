# ADR-013: Batched Weekly Audit Collect/Finalize and Cumulative 429 Circuit Breaker

- **Status:** Accepted (`APPROVED 2026-12-21`)
- **Supersedes / Amends:** Amends [ADR-009](ADR-009-staggered-batches-catalog-and-self-healing.md) for weekly funnel audits and per-host rate-limit circuit breaking.

## Context

As monitored ATS boards scaled past 1,000 verified companies, a monolithic weekly audit (`weekly_audit.py` running all configured sources, direct career pages, health sweeps, recursive discovery, and Gemini diagnosis in a single 20-minute workflow) hit two failure modes:

1. **Intermittent `429 -> 200 -> 429` circuit-breaker bypass:** `job_monitor._record_host_status` cleared `_HOST_CONSECUTIVE_429[host]` on every non-429/999 response. When a rate-limited host (notably `www.linkedin.com`) returned alternating `429` and `200` responses, the breaker never tripped and backoff sleeps consumed 12+ minutes until GitHub Actions cancelled the runner.
2. **Unbounded audit runtime & cron overlap:** Running every source inside one weekly job left zero headroom for `board_health`, discovery, or Gemini, and risked overlapping daily ingest/dispatch workflows on the shared `repo-state-writer` concurrency group.

## Decision

1. **Cumulative Per-Host `429`/`999` Circuit Breaker (`job_monitor.py`):**
   - Keep `MAX_CONSECUTIVE_429_PER_HOST = 4` and add `MAX_TOTAL_429_PER_HOST = 10` (`_HOST_TOTAL_429`).
   - Intermittent `HTTP 200`s reset only `_HOST_CONSECUTIVE_429[host]`, never `_HOST_TOTAL_429[host]`. Both counters clear only via `reset_host_circuit_breakers()` at run/batch boundaries.
   - Immediately return from `safe_get` / `safe_post` without sleeping once `_record_host_status` opens the breaker.
   - Bound `fetch_linkedin` with explicit `max_seconds: float = 90.0` and `max_details: int = _LINKEDIN_DETAIL_LIMIT`, recording `pagination_stops["time_cap"]` on deadline exhaustion.
2. **Atomic Weekly Audit Staging (`audit_staging.py` → `state/audit_staging.json`):**
   - Persist only compact per-batch aggregates (source health, funnel counters, top rejection reasons, rate-limit counts, top near-misses, role/skill candidates, ATS board hints, career-page match counts, Glassdoor domain samples) — never raw HTML, full descriptions, or PII.
   - Atomic `.tmp` + `os.replace`, corruption `.quarantine`, 2-week ISO retention, idempotent per-batch key overwrite, `DEGRADED m/4` detection, and idempotent `finalized_at` double-run guard.
   - Allowlisted in `scripts/commit_state.sh` under the fail-closed `private_export=true` guard.
3. **4 Staggered Sunday Collect Batches + `finalize-or-full` (`weekly_audit_batches.yml`, `weekly_audit.yml`):**
   - `.github/workflows/weekly_audit_batches.yml` runs `--mode collect --batch 1/4..4/4` on Sundays at `01:17`, `04:17`, `07:17`, `10:17 UTC` (`timeout-minutes: 12`, `MAX_AUDIT_COLLECT_SECONDS = 360`), with zero cron overlap against `job_ingest_batches.yml` (`00:17`, `03:17`, `06:17`, `09:17`, `10:47`, `11:47 UTC`) or `job_monitor.yml` (`12:17 UTC`).
   - `.github/workflows/weekly_audit.yml` preserves its single `cron: '30 11 * * 0'` contract (maintaining 100% compatibility with `core_setup.toggle_audit_schedule`, ChatOps, and the setup wizard) and executes `python weekly_audit.py --mode finalize-or-full` (`timeout-minutes: 15`), finalizing staged batches when present or falling back to bounded `--mode full` on manual/first runs.

## Consequences

- Each weekly audit collect slice finishes well within its 12-minute runner limit and cannot be hung by intermittent `429` responses.
- Partial batch failures surface visibly via `PARTIAL COVERAGE (DEGRADED m/4)` in both `weekly_audit_report.md` and Telegram while preventing duplicate finalization.
- Formula Lock (`70/30` weights, `4.0` floor, `40%` fit threshold) and `data/latest_audit.json` schema v1 remain unchanged.
