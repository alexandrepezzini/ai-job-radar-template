"""Offline tests for batched weekly audit, cumulative 429 breaker, and workflow schedule isolation."""

from __future__ import annotations

import os
import re
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest import mock

import audit_staging
import job_monitor as mv
import weekly_audit as audit

REPO = Path(__file__).resolve().parent.parent


class _FakeResponse:
    def __init__(self, status_code: int, text: str = "", headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}

    def json(self) -> Any:
        import json

        return json.loads(self.text) if self.text else {}


class Cumulative429BreakerTests(unittest.TestCase):
    def setUp(self) -> None:
        mv.reset_host_circuit_breakers()
        mv.RATE_LIMIT_STATS.clear()

    def tearDown(self) -> None:
        mv.reset_host_circuit_breakers()
        mv.RATE_LIMIT_STATS.clear()

    def test_intermittent_429_and_200_trips_cumulative_breaker(self) -> None:
        """Alternating 429 -> 200 responses must still trip the host breaker at MAX_TOTAL_429_PER_HOST."""
        host = "www.linkedin.com"
        seq: list[_FakeResponse] = []
        for _ in range(mv.MAX_TOTAL_429_PER_HOST):
            seq.append(_FakeResponse(429))
            seq.append(_FakeResponse(200, text="ok"))
        seq.append(_FakeResponse(200, text="should-never-run"))
        calls = {"count": 0}

        def fake_get(*_args: object, **_kwargs: object) -> _FakeResponse:
            idx = calls["count"]
            calls["count"] += 1
            return seq[min(idx, len(seq) - 1)]

        with (
            mock.patch.object(mv, "https_target", return_value=(f"https://{host}/jobs/view/1", host, "/jobs/view/1")),
            mock.patch.object(mv._PUBLIC_CLIENT, "get", side_effect=fake_get),
            mock.patch.object(mv.time, "sleep", return_value=None),
        ):
            for _ in range(mv.MAX_TOTAL_429_PER_HOST - 1):
                resp = mv.safe_get(f"https://{host}/jobs/view/1", max_retries=2, return_rate_limit_response=True)
                if resp is None:
                    self.fail("Expected HTTP 200 response before cumulative breaker limit")
                self.assertEqual(resp.status_code, 200)
                self.assertNotIn(host, mv._CIRCUIT_OPEN_HOSTS)

            # 10th cumulative 429 opens the breaker immediately without retrying
            tripped = mv.safe_get(f"https://{host}/jobs/view/99", max_retries=2, return_rate_limit_response=True)
            if tripped is None:
                self.fail("Expected rate-limit response on tripping call")
            self.assertEqual(tripped.status_code, 429)
            self.assertIn(host, mv._CIRCUIT_OPEN_HOSTS)

            before = calls["count"]
            short = mv.safe_get(f"https://{host}/jobs/view/100", max_retries=2, return_rate_limit_response=True)
            self.assertIsNone(short)
            self.assertEqual(calls["count"], before)

        mv.reset_host_circuit_breakers()
        self.assertNotIn(host, mv._CIRCUIT_OPEN_HOSTS)

    def test_fetch_linkedin_honors_max_details_and_max_seconds(self) -> None:
        cards_html = "".join(
            f"<li>"
            f'<a class="base-card__full-link" href="https://www.linkedin.com/jobs/view/{1000 + i}"></a>'
            f'<h3 class="base-search-card__title">Senior Support Engineer {i}</h3>'
            f'<h4 class="base-search-card__subtitle">Acme {i}</h4>'
            f'<span class="job-search-card__location">Brazil</span>'
            f"</li>"
            for i in range(6)
        )
        detail_calls = {"count": 0}

        def fake_safe_get(url: str, **_kwargs: object) -> _FakeResponse:
            if "seeMoreJobPostings" in url:
                return _FakeResponse(200, text=cards_html)
            detail_calls["count"] += 1
            return _FakeResponse(200, text='<div class="show-more-less-html__markup">Remote SQL API Linux</div>')

        with (
            mock.patch.object(mv, "safe_get", side_effect=fake_safe_get),
            mock.patch.object(
                mv,
                "https_target",
                side_effect=lambda u, *_a, **_kw: (u, "www.linkedin.com", "/" + u.split("linkedin.com/", 1)[1]),
            ),
            mock.patch.object(mv.cfg, "title_rejection_reason", return_value=None),
        ):
            jobs = mv.fetch_linkedin("Support Engineer", "Brazil", max_seconds=60.0, max_details=2)
            self.assertEqual(detail_calls["count"], 2)
            self.assertEqual(jobs.pagination_stops.get("detail_cap"), 1)

            # Time cap stops immediately before fetching any details
            detail_calls["count"] = 0
            clock = iter([100.0, 200.0, 200.0])
            with mock.patch.object(mv.time, "monotonic", side_effect=lambda: next(clock, 300.0)):
                timed = mv.fetch_linkedin("Support Engineer", "Brazil", max_seconds=1.0, max_details=5)
            self.assertEqual(detail_calls["count"], 0)
            self.assertEqual(timed.pagination_stops.get("time_cap"), 1)


class AuditStagingAndBatchedFlowTests(unittest.TestCase):
    def test_staging_quarantine_idempotency_and_finalize_guard(self) -> None:
        now = datetime(2026, 12, 20, 4, 17, tzinfo=UTC)
        week_id = audit_staging.week_id_for(now)
        with tempfile.TemporaryDirectory() as tmp:
            stg_path = Path(tmp) / "audit_staging.json"
            stg_path.write_text("{broken", encoding="utf-8")

            loaded = audit_staging.load_audit_staging(stg_path)
            self.assertEqual(loaded["weeks"], {})
            self.assertTrue((Path(tmp) / "audit_staging.json.quarantine").exists())

            def _record(
                state: dict[str, object],
                *,
                batch_index: int,
                fetched_count: int,
                unique_count: int,
                budget_exceeded: bool = False,
            ) -> dict[str, object]:
                return audit_staging.record_audit_batch(
                    state,
                    week_id=week_id,
                    batch_index=batch_index,
                    batch_total=4,
                    fetched_count=fetched_count,
                    unique_count=unique_count,
                    duplicates=0,
                    malformed=0,
                    best_fit=65.0,
                    salary_counts={"true": 1, "false": 0, "none": 1},
                    health={
                        "Greenhouse": {
                            "jobs": 3,
                            "errors": 0,
                            "collection_status": "complete",
                            "description_counts": {"description": 3, "title_location_only": 0, "missing": 0},
                            "failure_counts": {},
                            "pagination_stops": {},
                        }
                    },
                    sources={
                        "Greenhouse": {"fetched": 3, "unique": 3, "recent": 3, "mandatory": 2, "eligible": 1}
                    },
                    reasons={"Blocked location": 1},
                    rate_limit_stats={"www.linkedin.com:429": 2},
                    filter_misses=[],
                    fit_misses=[],
                    title_misses=[],
                    low_fit_misses=[],
                    description_candidates=[],
                    skill_candidates=[],
                    new_boards={"greenhouse": ["acme"]},
                    career_page_matches={"https://acme.example/careers": 1},
                    glassdoor_samples=[],
                    budget_exceeded=budget_exceeded,
                    now=now,
                )

            stg = _record(loaded, batch_index=1, fetched_count=3, unique_count=3)
            # Overwrite batch 1 idempotently (no double counting)
            stg = _record(stg, batch_index=1, fetched_count=4, unique_count=4)
            stg = _record(stg, batch_index=2, fetched_count=2, unique_count=2, budget_exceeded=True)
            audit_staging.save_audit_staging(stg, stg_path, now=now)
            reloaded = audit_staging.load_audit_staging(stg_path)
            self.assertTrue(audit_staging.has_pending_staged_week(reloaded, week_id))

            merged = audit_staging.merge_audit_week(reloaded, week_id, expected_total=4)
            self.assertFalse(merged["already_finalized"])
            self.assertEqual(merged["completed_batches"], [1, 2])
            self.assertEqual(merged["missing_batches"], [3, 4])
            self.assertEqual(merged["budget_exceeded_batches"], [2])
            self.assertTrue(merged["is_degraded"])
            self.assertEqual(merged["fetched_count"], 6)
            self.assertEqual(merged["unique_count"], 6)

            finalized = audit_staging.mark_week_finalized(reloaded, week_id, now=now)
            audit_staging.save_audit_staging(finalized, stg_path, now=now)
            post = audit_staging.load_audit_staging(stg_path)
            self.assertFalse(audit_staging.has_pending_staged_week(post, week_id))
            self.assertTrue(audit_staging.merge_audit_week(post, week_id)["already_finalized"])

    def test_collect_and_finalize_partial_emits_degraded_banner_and_guards_double_run(self) -> None:
        now = datetime(2026, 12, 20, 11, 30, tzinfo=UTC)
        profile = {
            "language": "en-US",
            "notification_channel": "telegram",
            "target_region": "Brazil",
            "network_connections": {},
        }
        sample_job = {
            "source": "Greenhouse",
            "company": "SyntheticCorp",
            "title": "Senior Support Engineer",
            "location": "Remote - Brazil",
            "url": "https://boards.greenhouse.io/syntheticcorp/jobs/1",
            "description": "Remote Brazil SQL Python Linux API troubleshooting",
            "published_dt": now,
            "posting_board": "syntheticcorp",
        }

        def _make_task(idx: int) -> tuple[str, object, tuple[object, ...]]:
            job = dict(sample_job, url=f"https://boards.greenhouse.io/syntheticcorp/jobs/{idx}")
            return ("Greenhouse", lambda j=job: [j], ())

        tasks = [_make_task(i) for i in range(4)]

        with tempfile.TemporaryDirectory() as tmp:
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                stg_path = Path(tmp) / "state" / "audit_staging.json"
                sent_texts: list[str] = []

                def _record_tg(_t: str, _c: str, text: str) -> bool:
                    sent_texts.append(text)
                    return True

                with (
                    mock.patch.object(audit, "enforce_private_actions_guard", return_value=None),
                    mock.patch.object(audit.cfg, "load_runtime_profile", return_value=profile),
                    mock.patch.object(audit.cfg, "DIRECT_CAREER_URLS", []),
                    mock.patch.object(audit.mv, "get_full_resume_text", return_value="Python SQL Linux API support"),
                    mock.patch.object(audit.mv, "iter_source_tasks", return_value=tasks),
                ):
                    for idx in (1, 2, 3):
                        res = audit.run_audit_collect_batch(idx, 4, staging_path=stg_path, now=now)
                        self.assertEqual(res["batch_index"], idx)
                        self.assertEqual(res["fetched_count"], 1)

                empty_discovery: dict[str, list[str]] = {"ats": [], "json_ld": [], "paused": []}
                with (
                    mock.patch.object(audit, "enforce_private_actions_guard", return_value=None),
                    mock.patch.object(audit.cfg, "load_runtime_profile", return_value=profile),
                    mock.patch.object(audit.mv, "get_full_resume_text", return_value="Python SQL Linux API support"),
                    mock.patch.object(audit, "analyze_with_gemini", return_value=[]),
                    mock.patch.object(audit, "_weekly_discovery", return_value=empty_discovery),
                    mock.patch.object(audit, "_update_glassdoor_registry", return_value=None),
                    mock.patch.object(audit.mv, "_send_telegram_text", side_effect=_record_tg),
                    mock.patch.dict(os.environ, {"TELEGRAM_TOKEN": "tok", "TELEGRAM_CHAT_ID": "123"}, clear=False),
                ):
                    fin = audit.run_audit_finalize(expected_total=4, staging_path=stg_path, now=now)
                    self.assertEqual(fin["status"], "degraded")
                    self.assertEqual(fin["missing_batches"], [4])

                    report = Path("weekly_audit_report.md").read_text(encoding="utf-8")
                    self.assertIn("DEGRADED 3/4", report)
                    self.assertEqual(len(sent_texts), 1)
                    self.assertIn("DEGRADED 3/4", sent_texts[0])

                    fin2 = audit.run_audit_finalize(expected_total=4, staging_path=stg_path, now=now)
                    self.assertEqual(fin2["status"], "already_finalized")
                    self.assertEqual(len(sent_texts), 1)
            finally:
                os.chdir(cwd)

    def test_private_repo_guard_blocks_collect_and_finalize(self) -> None:
        with mock.patch.object(audit, "enforce_private_actions_guard", side_effect=SystemExit(1)):
            with self.assertRaises(SystemExit):
                audit.run_audit_collect_batch(1, 4)
            with self.assertRaises(SystemExit):
                audit.run_audit_finalize()

    def test_weekly_audit_workflows_have_zero_cron_overlap_and_preserve_guards(self) -> None:
        ingest_wf = (REPO / ".github/workflows/job_ingest_batches.yml").read_text(encoding="utf-8")
        monitor_wf = (REPO / ".github/workflows/job_monitor.yml").read_text(encoding="utf-8")
        audit_batches_wf = (REPO / ".github/workflows/weekly_audit_batches.yml").read_text(encoding="utf-8")
        audit_wf = (REPO / ".github/workflows/weekly_audit.yml").read_text(encoding="utf-8")
        commit_sh = (REPO / "scripts/commit_state.sh").read_text(encoding="utf-8")

        batch_crons = re.findall(r"""cron:\s*['"]([^'"]+)['"]""", audit_batches_wf)
        ingest_crons = re.findall(r"""cron:\s*['"]([^'"]+)['"]""", ingest_wf)
        monitor_crons = re.findall(r"""cron:\s*['"]([^'"]+)['"]""", monitor_wf)
        audit_crons = re.findall(r"""cron:\s*['"]([^'"]+)['"]""", audit_wf)

        self.assertEqual(len(batch_crons), 4)
        self.assertEqual(audit_crons, ["30 11 * * 0"])

        batch_hm = {(c.split()[0], c.split()[1]) for c in batch_crons}
        other_hm = {(c.split()[0], c.split()[1]) for c in (*ingest_crons, *monitor_crons, *audit_crons)}
        self.assertFalse(batch_hm & other_hm, f"Cron overlap detected: {batch_hm & other_hm}")

        self.assertIn("permissions: {}", audit_batches_wf)
        self.assertIn("group: repo-state-writer", audit_batches_wf)
        self.assertIn("github.event.repository.private == true", audit_batches_wf)
        self.assertIn("timeout-minutes: 12", audit_batches_wf)
        self.assertIn("python weekly_audit.py --mode finalize-or-full", audit_wf)
        self.assertIn("state/audit_staging.json", audit_wf)
        self.assertIn("state/audit_staging.json", audit_batches_wf)
        self.assertIn("state/audit_staging.json) private_export=true", commit_sh)

    def test_reloc_probe_providers_exclude_nonexistent_greenhouse_eu(self) -> None:
        import board_health

        self.assertNotIn("greenhouse_eu", board_health._RELOC_PROBE_PROVIDERS)

    def test_relocate_rotten_entry_and_sweep_honor_inner_deadline(self) -> None:
        import board_health
        import company_catalog

        with tempfile.TemporaryDirectory() as tmp:
            cat_path = Path(tmp) / "company_catalog.json"
            rep_path = Path(tmp) / "board_health_report.json"
            entry = company_catalog.make_catalog_entry(company="SlowCo", ats="ashby", slug="slowco")
            entry["needs_relocation"] = True
            company_catalog.save_catalog([entry], path=cat_path)

            calls: list[str] = []

            def fake_get(url: str, **_kw: Any) -> Any:
                calls.append(url)
                return _FakeResponse(404, "{}")

            def fake_post(url: str, **_kw: Any) -> Any:
                calls.append(url)
                return _FakeResponse(404, "{}")

            ticks = iter([0.0, 0.0, 25.0, 25.0, 25.0])
            with mock.patch.object(board_health.time, "monotonic", side_effect=lambda: next(ticks, 25.0)):
                report = board_health.run_health_and_relocation_sweep(
                    catalog_path=cat_path,
                    report_path=rep_path,
                    max_relocations=5,
                    max_seconds=10,
                    http_get=fake_get,
                    http_post=fake_post,
                    now=datetime(2026, 12, 21, 14, 0, tzinfo=UTC),
                )

            self.assertEqual(report["skipped_budget_count"], 1)
            self.assertEqual(report["quarantined_count"], 0)
            self.assertGreaterEqual(report["active_count"], 1)
            self.assertLessEqual(len(calls), 2)
            entries_after = company_catalog.load_unified_entries(catalog_path=cat_path, include_quarantined=True)
            saved = {e["id"]: e for e in entries_after}
            self.assertEqual(saved[entry["id"]]["status"], "active")
            self.assertTrue(saved[entry["id"]]["needs_relocation"])

    def test_known_ats_boards_includes_company_catalog_and_skips_reprobe(self) -> None:
        import company_catalog

        with tempfile.TemporaryDirectory() as tmp:
            cat_path = Path(tmp) / "company_catalog.json"
            entries = [
                company_catalog.make_catalog_entry(company="Anthropic", ats="greenhouse", slug="anthropic"),
                company_catalog.make_catalog_entry(company="1Password", ats="ashby", slug="1password"),
                company_catalog.make_catalog_entry(company="15Five", ats="lever", slug="15five"),
            ]
            company_catalog.save_catalog(entries, path=cat_path)

            raw_jobs = [
                {
                    "url": "https://boards.greenhouse.io/anthropic/jobs/1",
                    "description": "Also https://boards.greenhouse.io/brandnewco/jobs/2",
                },
                {
                    "url": "https://jobs.ashbyhq.com/1password/abc",
                    "description": "Also https://jobs.lever.co/15five/xyz",
                },
            ]
            probed: list[str] = []

            def fake_check(_ats: str, url: str, _title_key: str, **_kw: Any) -> bool:
                probed.append(url)
                return "brandnewco" in url

            with (
                mock.patch.object(company_catalog, "CATALOG_PATH", cat_path),
                mock.patch.object(audit.cfg, "TITLE_KEYWORDS", ["support engineer"]),
                mock.patch.object(audit, "load_registry", return_value={"greenhouse": [], "lever": [], "ashby": []}),
                mock.patch.object(audit, "_board_has_matching_title", side_effect=fake_check),
                mock.patch.object(
                    audit, "register_boards", side_effect=lambda d: [f"{k}:{s}" for k, vs in d.items() for s in vs]
                ),
            ):
                discovered = audit.discover_new_ats_boards(raw_jobs)
                self.assertEqual(discovered, {"greenhouse": ["brandnewco"]})

                added = audit.auto_register_verified_boards(
                    {"greenhouse": ["anthropic", "brandnewco"], "ashby": ["1password"], "lever": ["15five"]}
                )
                self.assertEqual(added, ["greenhouse:brandnewco"])
                self.assertEqual(len(probed), 1)
                self.assertIn("brandnewco", probed[0])

    def test_auto_register_verified_boards_honors_max_seconds(self) -> None:
        import company_catalog

        probed: list[str] = []

        def fake_check(_ats: str, url: str, _title_key: str, **_kw: Any) -> bool:
            probed.append(url)
            return False

        with tempfile.TemporaryDirectory() as tmp:
            cat_path = Path(tmp) / "company_catalog.json"
            company_catalog.save_catalog([], path=cat_path)
            ticks = iter([0.0, 0.0, 100.0, 100.0])
            with (
                mock.patch.object(company_catalog, "CATALOG_PATH", cat_path),
                mock.patch.object(audit.cfg, "TITLE_KEYWORDS", ["support engineer"]),
                mock.patch.object(audit, "load_registry", return_value={"greenhouse": [], "lever": [], "ashby": []}),
                mock.patch.object(audit, "_board_has_matching_title", side_effect=fake_check),
                mock.patch.object(audit.time, "monotonic", side_effect=lambda: next(ticks, 100.0)),
            ):
                audit.auto_register_verified_boards(
                    {"greenhouse": ["slugone", "slugtwo", "slugthree"]},
                    max_seconds=10,
                )
        self.assertEqual(len(probed), 1)


if __name__ == "__main__":
    unittest.main()
