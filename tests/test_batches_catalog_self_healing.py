"""Offline regression tests for staggered batches, verified public catalog, 15 ATS adapters, and self-healing."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

import ats_adapters
import batch_staging
import board_health
import company_catalog
import job_monitor
import matches_export

REPO = Path(__file__).resolve().parents[1]
VALID_POSTING_HASH = "a" * 64


def _load_state_persistence_helper() -> Any:
    spec = importlib.util.spec_from_file_location(
        "_state_persistence_helper",
        REPO / "tests/test_state_persistence.py",
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Could not load tests/test_state_persistence.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FakeResponse:
    def __init__(self, status_code: int, *, json_data: object = None, text: str = "") -> None:
        self.status_code = status_code
        self._json_data = json_data
        self.text = text
        self.content = text.encode("utf-8")
        self.headers: dict[str, str] = {"Content-Type": "text/plain"}

    def json(self) -> object:
        if isinstance(self._json_data, Exception):
            raise self._json_data
        return self._json_data


def _sample_entry(
    ats: company_catalog.SupportedAts = "greenhouse",
    slug: str = "acme",
    *,
    company: str = "Acme Cloud",
    endpoint: str | None = None,
    base_url: str | None = None,
    careers_url: str | None = None,
    needs_relocation: bool = False,
) -> company_catalog.CatalogEntry:
    entry = company_catalog.make_catalog_entry(
        company=company,
        ats=ats,
        slug=slug,
        endpoint=endpoint,
        base_url=base_url,
        careers_url=careers_url,
        verified_at="2026-12-01T00:00:00+00:00",
    )
    entry["needs_relocation"] = needs_relocation
    return entry


class CatalogTests(unittest.TestCase):
    def test_stratified_batch_slicing_partitions_active_entries_disjointly(self) -> None:
        entries = [
            _sample_entry("greenhouse", f"gh-{idx}", company=f"GH {idx}") for idx in range(8)
        ] + [
            _sample_entry("lever", f"lv-{idx}", company=f"LV {idx}") for idx in range(6)
        ] + [
            _sample_entry("ashby", f"ash-{idx}", company=f"Ash {idx}") for idx in range(4)
        ]
        quarantined = _sample_entry("workable", "q-co", company="Quarantined Co")
        quarantined["status"] = "quarantined"
        entries.append(quarantined)

        slices = [company_catalog.slice_entries_for_batch(entries, idx, 6) for idx in range(1, 7)]
        seen_ids: list[str] = []
        for batch in slices:
            self.assertFalse(any(item["status"] == "quarantined" for item in batch))
            seen_ids.extend(item["id"] for item in batch)

        expected_active_ids = sorted(e["id"] for e in entries if e["status"] == "active")
        self.assertEqual(len(seen_ids), len(expected_active_ids))
        self.assertEqual(sorted(seen_ids), expected_active_ids)

        with self.assertRaises(ValueError):
            company_catalog.slice_entries_for_batch(entries, 0, 6)
        with self.assertRaises(ValueError):
            company_catalog.slice_entries_for_batch(entries, 7, 6)
        with self.assertRaises(ValueError):
            company_catalog.slice_entries_for_batch(entries, 1, 0)

    def test_record_fetch_outcome_preserves_rate_limits_and_flags_rotten_endpoints(self) -> None:
        entry = _sample_entry("lever", "acme-rotten")
        now = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)

        # HTTP 429 and 999 never increment failures or trigger relocation.
        rate_limited = company_catalog.record_fetch_outcome(entry, http_status=429, job_count=0, now=now)
        rate_limited = company_catalog.record_fetch_outcome(rate_limited, http_status=999, job_count=0, now=now)
        self.assertEqual(rate_limited["consecutive_rate_limits"], 2)
        self.assertEqual(rate_limited["consecutive_failures"], 0)
        self.assertFalse(rate_limited["needs_relocation"])

        # Two consecutive 404s flag relocation.
        one_404 = company_catalog.record_fetch_outcome(entry, http_status=404, job_count=0, now=now)
        self.assertFalse(one_404["needs_relocation"])
        two_404 = company_catalog.record_fetch_outcome(one_404, http_status=404, job_count=0, now=now)
        self.assertTrue(two_404["needs_relocation"])
        self.assertEqual(two_404["consecutive_failures"], 2)

        # Five consecutive 200+0 flag relocation.
        zero_cur = entry
        for step in range(4):
            zero_cur = company_catalog.record_fetch_outcome(zero_cur, http_status=200, job_count=0, now=now)
            self.assertFalse(zero_cur["needs_relocation"], f"unexpected flag at step {step + 1}")
        zero_five = company_catalog.record_fetch_outcome(zero_cur, http_status=200, job_count=0, now=now)
        self.assertTrue(zero_five["needs_relocation"])
        self.assertEqual(zero_five["consecutive_zero_jobs"], 5)

        # Healthy 200 with jobs resets all counters and reactivates quarantined entries.
        two_404["status"] = "quarantined"
        revived = company_catalog.record_fetch_outcome(two_404, http_status=200, job_count=3, now=now)
        self.assertEqual(revived["status"], "active")
        self.assertEqual(revived["consecutive_failures"], 0)
        self.assertEqual(revived["consecutive_zero_jobs"], 0)
        self.assertEqual(revived["consecutive_rate_limits"], 0)
        self.assertFalse(revived["needs_relocation"])
        self.assertEqual(revived["last_job_count"], 3)

    def test_checked_in_public_catalog_has_zero_pii_and_expected_coverage(self) -> None:
        cat_path = REPO / "state/company_catalog.json"
        raw_text = cat_path.read_text(encoding="utf-8")
        low_text = raw_text.lower()
        for forbidden in ("@", "pezzini", "jobalerts"):
            self.assertNotIn(forbidden, low_text)

        entries = company_catalog.load_catalog(cat_path)
        self.assertGreaterEqual(len(entries), 500)
        allowed_cats = {"top_it", "cyber", "outsourcing", "faang"}
        self.assertTrue({e["category"] for e in entries}.issubset(allowed_cats))
        self.assertEqual(len({e["id"] for e in entries}), len(entries))


class BatchStagingAndDispatchTests(unittest.TestCase):
    def test_staging_idempotency_monotonic_funnel_quarantine_and_brl_salary_flag(self) -> None:
        root = Path(self.enterContext(TemporaryDirectory(prefix="tmp_batches_", dir=REPO)))
        staging_path = root / "state/batch_staging.json"
        now = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
        cid = batch_staging.cycle_id_for(now)

        cand_v1 = {
            "id": VALID_POSTING_HASH,
            "title": "Senior Security Support Engineer",
            "company": "Acme Cloud",
            "location": "Remote - Brazil",
            "source": "Greenhouse",
            "url": "https://boards.greenhouse.io/acme/jobs/1",
            "fit_percent": 75.0,
            "salary_info": "R$ 20,000/mo",
            "salary_meets": True,
            "matched_at": now.isoformat(),
            "description_excerpt": "AWS, Kubernetes, Python",
            "schedule": "09:00-18:00 (UTC-03:00, from EST)",
            "top_ats": ["AWS", "Python"],
            "missing": ["terraform"],
        }
        state = batch_staging.load_staging(staging_path)
        state = batch_staging.record_batch_result(
            state,
            cycle_id=cid,
            batch_index=1,
            batch_total=6,
            candidates=[cand_v1],
            evaluated_gaps=[{"hash": VALID_POSTING_HASH, "missing": ["terraform"]}],
            funnel={"fetched": 1, "unique": 1, "passed_age": 1, "passed_mandatory": 0, "met_threshold": 0},
            by_source={"Greenhouse": 1},
            matched_by_source={"Greenhouse": 1},
            rejection_counts={"other": 1},
            demanded_skills={"aws": 1},
            gap_skills={"terraform": 1},
            boards_checked=5,
            boards_failed=0,
            now=now,
        )
        # Idempotent overwrite of batch 1 with higher fit keeps the highest score and one batch key.
        cand_v2 = {**cand_v1, "fit_percent": 88.5}
        state = batch_staging.record_batch_result(
            state,
            cycle_id=cid,
            batch_index=1,
            batch_total=6,
            candidates=[cand_v2],
            evaluated_gaps=[{"hash": VALID_POSTING_HASH, "missing": ["terraform"]}],
            funnel={"fetched": 1, "unique": 1, "passed_age": 0, "passed_mandatory": 0, "met_threshold": 0},
            by_source={"Greenhouse": 1},
            matched_by_source={"Greenhouse": 1},
            rejection_counts={"other": 1},
            demanded_skills={"aws": 1},
            gap_skills={"terraform": 1},
            boards_checked=5,
            boards_failed=0,
            now=now,
        )
        batch_staging.save_staging(state, staging_path, now=now)

        loaded = batch_staging.load_staging(staging_path)
        self.assertTrue(batch_staging.has_pending_staged_cycle(loaded, cid))
        payload = batch_staging.merge_undispatched_cycles(loaded, cid, expected_total=6)
        self.assertEqual(payload["completed_batches"], [1])
        self.assertEqual(payload["missing_batches"], [2, 3, 4, 5, 6])
        self.assertTrue(payload["is_degraded"])
        self.assertEqual(len(payload["candidates"]), 1)
        self.assertEqual(payload["candidates"][0]["fit_percent"], 88.5)
        self.assertIs(payload["candidates"][0]["salary_meets"], True)
        # Bottom-up clamping maintains strict descending monotonic invariant even when raw counters lag.
        funnel = payload["funnel"]
        self.assertGreaterEqual(funnel["fetched"], funnel["unique"])
        self.assertGreaterEqual(funnel["unique"], funnel["passed_age"])
        self.assertGreaterEqual(funnel["passed_age"], funnel["passed_mandatory"])
        self.assertGreaterEqual(funnel["passed_mandatory"], funnel["met_threshold"])
        self.assertGreaterEqual(funnel["met_threshold"], 1)

        marked = batch_staging.mark_cycles_dispatched(loaded, [cid], now=now)
        batch_staging.save_staging(marked, staging_path, now=now)
        reloaded = batch_staging.load_staging(staging_path)
        self.assertFalse(batch_staging.has_pending_staged_cycle(reloaded, cid))
        self.assertEqual(reloaded["cycles"][cid]["batches"]["1"]["candidates_count"], 1)
        self.assertNotIn("candidates", reloaded["cycles"][cid]["batches"]["1"])
        already = batch_staging.merge_undispatched_cycles(reloaded, cid, expected_total=6)
        self.assertTrue(already["already_dispatched"])

        # Corrupt staging file creates a .quarantine backup and resets cleanly.
        staging_path.write_text("{corrupt-json", encoding="utf-8")
        recovered = batch_staging.load_staging(staging_path)
        self.assertEqual(recovered["cycles"], {})
        self.assertTrue(staging_path.with_name("batch_staging.json.quarantine").exists())

    def test_run_dispatch_localizes_degraded_notice_exports_v1_snapshot_and_is_idempotent(self) -> None:
        root = Path(self.enterContext(TemporaryDirectory(prefix="tmp_dispatch_", dir=REPO)))
        now = datetime(2026, 12, 15, 12, 17, tzinfo=UTC)
        cid = batch_staging.cycle_id_for(now)
        cand = {
            "id": VALID_POSTING_HASH,
            "title": "Senior Cloud Engineer",
            "company": "Acme Cloud",
            "location": "Remote - Brazil",
            "source": "Greenhouse",
            "url": "https://boards.greenhouse.io/acme/jobs/1",
            "fit_percent": 90.0,
            "salary_info": "R$ 20,000/mo",
            "salary_meets": True,
            "matched_at": now.isoformat(),
            "description_excerpt": "AWS, Kubernetes, Python",
            "schedule": "Flexible / async timezone",
            "top_ats": ["AWS", "Python"],
            "missing": ["terraform"],
        }
        base_state = batch_staging.record_batch_result(
            batch_staging._default_staging(),
            cycle_id=cid,
            batch_index=1,
            batch_total=6,
            candidates=[cand],
            evaluated_gaps=[{"hash": VALID_POSTING_HASH, "missing": ["terraform"]}],
            funnel={"fetched": 5, "unique": 4, "passed_age": 3, "passed_mandatory": 2, "met_threshold": 1},
            by_source={"Greenhouse": 5},
            matched_by_source={"Greenhouse": 1},
            rejection_counts={"other": 1},
            demanded_skills={"AWS": 2},
            gap_skills={"Terraform": 1},
            boards_checked=3,
            boards_failed=0,
            now=now,
        )

        locale_expectations = (
            ("en-US", "Partial batch coverage: 1/6", "R$ 20,000/mo (estimate meets your minimum)"),
            ("pt-BR", "Cobertura parcial de lotes: 1/6", "R$ 20,000/mo (estimativa atende ao seu mínimo)"),
            ("es-MX", "Cobertura parcial de lotes: 1/6", "R$ 20,000/mo (la estimación alcanza tu mínimo)"),
        )
        for locale, expected_notice, expected_salary in locale_expectations:
            staging_path = root / f"staging_{locale}.json"
            matches_path = root / f"matches_{locale}.json"
            seen_path = str(root / f"seen_{locale}.json")
            batch_staging.save_staging(base_state, staging_path, now=now)

            sent_bodies: list[str] = []

            def _capture_email(_subj: str, body: str, *, _bodies: list[str] = sent_bodies) -> bool:
                _bodies.append(body)
                return True

            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(
                    job_monitor.cfg,
                    "load_runtime_profile",
                    return_value={"language": locale, "notification_channel": "email"},
                ),
                patch.object(job_monitor, "send_email_digest", side_effect=_capture_email),
            ):
                first = job_monitor.run_dispatch(
                    export_local=True,
                    expected_total=6,
                    staging_path=staging_path,
                    matches_path=matches_path,
                    seen_path=seen_path,
                    now=now,
                )
                second = job_monitor.run_dispatch(
                    export_local=True,
                    expected_total=6,
                    staging_path=staging_path,
                    matches_path=matches_path,
                    seen_path=seen_path,
                    now=now,
                )

            self.assertFalse(first["already_dispatched"])
            self.assertTrue(first["is_degraded"])
            self.assertEqual(first["sent"], 1)
            self.assertTrue(second["already_dispatched"])
            self.assertEqual(second["sent"], 0)
            self.assertEqual(len(sent_bodies), 1)
            self.assertIn(expected_notice, sent_bodies[0])
            self.assertIn(expected_salary, sent_bodies[0])

            snapshot = matches_export.read_snapshot(matches_path, "matches")
            self.assertEqual(snapshot["schema_version"], 1)
            self.assertEqual(len(snapshot["matches"]), 1)
            self.assertEqual(snapshot["matches"][0]["fit_percent"], 90.0)

    def test_ingest_batch_runs_and_records_time_budget_stop(self) -> None:
        root = Path(self.enterContext(TemporaryDirectory(prefix="tmp_ingest_", dir=REPO)))
        cat_path = root / "state/company_catalog.json"
        staging_path = root / "state/batch_staging.json"
        now = datetime(2026, 12, 15, 3, 17, tzinfo=UTC)
        company_catalog.save_catalog(
            [_sample_entry("greenhouse", f"acme-{i}", company=f"Acme {i}") for i in range(6)],
            path=cat_path,
            now=now,
        )

        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(company_catalog, "_legacy_entries", return_value=[]),
            patch.object(
                job_monitor.cfg,
                "load_runtime_profile",
                return_value={"language": "en-US", "target_region": "Brazil"},
            ),
            patch.object(job_monitor, "get_full_resume_text", return_value="Python AWS Linux Kubernetes"),
            patch.object(job_monitor.ats_adapters, "fetch_catalog_entry", return_value={
                "jobs": [{
                    "source": "Greenhouse",
                    "company": "Acme 1",
                    "title": "Cloud Support Engineer",
                    "location": "Remote - Brazil",
                    "url": "https://boards.greenhouse.io/acme-1/jobs/10",
                    "description": "Remote Linux AWS Python Kubernetes role.",
                    "published_dt": now,
                }],
                "http_status": 200,
                "error": None,
            }),
            patch.object(job_monitor, "passes_mandatory_filters", return_value=(True, "Not disclosed")),
            patch.object(
                job_monitor,
                "evaluate_job_fit",
                return_value={
                    "fit_percent": 82.0,
                    "req_percent": 85.0,
                    "tfidf_percent": 75.0,
                    "top_ats": ["AWS", "Linux"],
                    "missing": [],
                },
            ),
        ):
            summary = job_monitor.run_ingest_batch(
                batch_index=2,
                batch_total=6,
                max_seconds=60,
                catalog_path=cat_path,
                staging_path=staging_path,
                now=now,
            )
            self.assertEqual(summary["boards_checked"], 1)
            self.assertEqual(summary["staged_matches"], 1)
            self.assertFalse(summary["budget_exceeded"])

            # Expired monotonic budget stops before hitting batch slice when max_seconds <= 0.
            expired = job_monitor.run_ingest_batch(
                batch_index=3,
                batch_total=6,
                max_seconds=0,
                catalog_path=cat_path,
                staging_path=staging_path,
                now=now,
            )
            self.assertTrue(expired["budget_exceeded"])
            self.assertEqual(expired["boards_checked"], 0)


class AtsAdaptersAndCircuitBreakerTests(unittest.TestCase):
    def test_all_fifteen_ats_adapters_normalize_with_pinned_transport(self) -> None:
        calls: list[tuple[str, str, str | None, bool]] = []

        def fake_get(url: str, **kwargs: object) -> _FakeResponse | None:
            ats_kw = kwargs.get("ats")
            calls.append(("GET", url, ats_kw if isinstance(ats_kw, str) else None, bool(kwargs.get("allow_redirects"))))
            if "boards-api.greenhouse.io" in url or "boards-api.eu.greenhouse.io" in url:
                return _FakeResponse(
                    200,
                    json_data={
                        "jobs": [{
                            "title": "Support Engineer",
                            "location": {"name": "Remote"},
                            "absolute_url": "https://boards.greenhouse.io/x/jobs/1",
                            "content": "<p>Python Linux</p>",
                            "updated_at": "2026-12-10T10:00:00Z",
                        }]
                    },
                )
            if "api.ashbyhq.com" in url:
                return _FakeResponse(
                    200,
                    json_data={
                        "jobs": [{
                            "title": "Security Engineer",
                            "location": "Brazil",
                            "isRemote": True,
                            "jobUrl": "https://jobs.ashbyhq.com/x/1",
                            "descriptionPlain": "Cloud security",
                            "publishedAt": "2026-12-10T10:00:00Z",
                        }]
                    },
                )
            if "api.lever.co" in url or "api.eu.lever.co" in url:
                return _FakeResponse(
                    200,
                    json_data=[{
                        "text": "SRE",
                        "categories": {"location": "Remote"},
                        "hostedUrl": "https://jobs.lever.co/x/1",
                        "descriptionPlain": "Kubernetes",
                        "createdAt": 1765360800000,
                    }],
                )
            if "api.smartrecruiters.com" in url:
                return _FakeResponse(
                    200,
                    json_data={
                        "content": [{
                            "id": "sr-1",
                            "name": "DevOps Engineer",
                            "location": {"city": "Sao Paulo", "country": "Brazil", "remote": True},
                            "releasedDate": "2026-12-10T10:00:00Z",
                        }]
                    },
                )
            if ".recruitee.com/api/offers/" in url:
                return _FakeResponse(
                    200,
                    json_data={
                        "offers": [{
                            "title": "Platform Engineer",
                            "location": "LATAM",
                            "remote": True,
                            "careers_url": "https://acme.recruitee.com/o/platform",
                            "description": "<p>Terraform</p>",
                            "created_at": "2026-12-10T10:00:00Z",
                        }]
                    },
                )
            if "api.inhire.app/job-posts/public/pages" in url:
                return _FakeResponse(
                    200,
                    json_data={
                        "tenantName": "InHire Co",
                        "jobsPage": [{
                            "jobId": "ih-1",
                            "displayName": "Technical Analyst",
                            "workplaceType": "Remote",
                            "location": "BR",
                            "lastPublishedAt": "2026-12-10T10:00:00Z",
                        }],
                    },
                )
            if "jobs.deel.com/deel/job-details/" in url:
                return _FakeResponse(
                    200,
                    text='"This remote engineer position works extensively with Kubernetes, AWS, and Linux systems."',
                )
            if "www.deel.com/careers/" in url:
                uuid = "12345678-aaaa-bbbb-cccc-111111111111"
                stream = (
                    '{\\"title\\":\\"Solutions Engineer\\",\\"location_name\\":\\"Worldwide\\",'
                    f'\\"external_link\\":\\"https://jobs.deel.com/deel/job-details/{uuid}/application\\"}}'
                )
                return _FakeResponse(200, text=stream)
            if "vacancy-sitemap.xml" in url:
                return _FakeResponse(
                    200,
                    text="<urlset><url><loc>https://career.sigma.software/vacancy/cloud-engineer</loc></url></urlset>",
                )
            if "career.sigma.software/vacancy/" in url:
                return _FakeResponse(
                    200,
                    text="<h1>Cloud Engineer</h1><div class='vacancy-card-new__tags'>Remote</div><main>AWS</main>",
                )
            if "www.amazon.jobs/en/search.json" in url:
                return _FakeResponse(
                    200,
                    json_data={
                        "jobs": [{
                            "id_icims": "amz-1",
                            "title": "Support Engineer",
                            "normalized_location": "Remote",
                            "job_path": "/en/jobs/1/support-engineer",
                            "description": "Linux AWS",
                            "posted_date": "2026-12-10T10:00:00Z",
                        }]
                    },
                )
            if "www.atlassian.com/endpoint/careers/listings" in url:
                return _FakeResponse(
                    200,
                    json_data=[{
                        "title": "Site Reliability Engineer",
                        "locations": ["Remote - Americas"],
                        "portalJobPost": {
                            "portalUrl": "https://www.atlassian.com/company/careers/details/1",
                            "updatedDate": "2026-12-10T10:00:00Z",
                        },
                        "overview": "Kubernetes AWS",
                    }],
                )
            if "example.org/careers" in url:
                ld_json = json.dumps({
                    "@context": "https://schema.org",
                    "@type": "JobPosting",
                    "title": "Cloud Security Engineer",
                    "url": "https://example.org/careers/sec-1",
                    "hiringOrganization": {"@type": "Organization", "name": "Example Org"},
                    "jobLocation": {"@type": "Place", "address": "Remote"},
                    "description": "AWS IAM security",
                    "datePosted": "2026-12-10T10:00:00Z",
                })
                return _FakeResponse(200, text=f'<script type="application/ld+json">{ld_json}</script>')
            return _FakeResponse(404)

        def fake_post(url: str, **kwargs: object) -> _FakeResponse | None:
            ats_kw = kwargs.get("ats")
            ats_str = ats_kw if isinstance(ats_kw, str) else None
            calls.append(("POST", url, ats_str, bool(kwargs.get("allow_redirects"))))
            if "apply.workable.com" in url:
                return _FakeResponse(
                    200,
                    json_data={
                        "results": [{
                            "title": "QA Engineer",
                            "shortcode": "W123",
                            "remote": True,
                            "location": {"country": "Brazil"},
                            "published": "2026-12-10T10:00:00Z",
                        }]
                    },
                )
            if "myworkdayjobs.com" in url:
                return _FakeResponse(
                    200,
                    json_data={
                        "jobPostings": [{
                            "title": "Support Specialist",
                            "externalPath": "/job/Remote/Support_1",
                            "locationsText": "Remote",
                        }]
                    },
                )
            return _FakeResponse(404)

        test_cases: list[tuple[company_catalog.CatalogEntry, str]] = [
            (_sample_entry("greenhouse", "acme"), "Greenhouse"),
            (_sample_entry("greenhouse_eu", "acme-eu"), "Greenhouse EU"),
            (_sample_entry("lever", "acme"), "Lever"),
            (_sample_entry("lever_eu", "acme-eu"), "Lever EU"),
            (_sample_entry("ashby", "acme"), "Ashby"),
            (_sample_entry("smartrecruiters", "acme"), "SmartRecruiters"),
            (_sample_entry("workable", "acme"), "Workable"),
            (_sample_entry("recruitee", "acme"), "Recruitee"),
            (_sample_entry("inhire", "acme"), "InHire"),
            (
                _sample_entry(
                    "workday",
                    "kyndryl",
                    company="Kyndryl",
                    endpoint="https://kyndryl.wd5.myworkdayjobs.com/wday/cxs/kyndryl/KyndrylProfessionalCareers/jobs",
                    base_url="https://kyndryl.wd5.myworkdayjobs.com/en-US/KyndrylProfessionalCareers",
                ),
                "Workday",
            ),
            (_sample_entry("deel_careers", "deel", endpoint="https://www.deel.com/careers/"), "Deel Careers"),
            (
                _sample_entry(
                    "sigma_sitemap",
                    "sigma-software",
                    endpoint="https://career.sigma.software/vacancy-sitemap.xml",
                ),
                "Sigma Software",
            ),
            (
                _sample_entry(
                    "amazon_jobs",
                    "amazon",
                    endpoint="https://www.amazon.jobs/en/search.json",
                ),
                "Amazon Jobs",
            ),
            (
                _sample_entry(
                    "atlassian_careers",
                    "atlassian",
                    endpoint="https://www.atlassian.com/endpoint/careers/listings",
                ),
                "Atlassian Careers",
            ),
            (
                _sample_entry(
                    "json_ld",
                    "example-org",
                    company="Example Org",
                    endpoint="https://example.org/careers",
                    careers_url="https://example.org/careers",
                ),
                "CareerPage (JSON-LD)",
            ),
        ]
        self.assertEqual({entry["ats"] for entry, _ in test_cases}, set(company_catalog.SUPPORTED_ATS))

        for entry, expected_source in test_cases:
            with self.subTest(ats=entry["ats"]):
                res = ats_adapters.fetch_catalog_entry(
                    entry,
                    target_region="Brazil",
                    http_get=fake_get,
                    http_post=fake_post,
                    robots_allow=lambda _u, _h: True,
                )
                self.assertEqual(res["http_status"], 200)
                self.assertIsNone(res["error"])
                self.assertTrue(res["jobs"], f"expected normalized jobs for {entry['ats']}")
                self.assertEqual(res["jobs"][0]["source"], expected_source)

        # Verify multi-region amazon country query mapping (Brazil -> BRA, United States -> USA).
        amazon_entry = _sample_entry("amazon_jobs", "amazon", endpoint="https://www.amazon.jobs/en/search.json")
        amazon_urls: list[str] = []

        def capture_amazon(url: str, **kwargs: object) -> _FakeResponse:
            amazon_urls.append(url)
            return fake_get(url, **kwargs) or _FakeResponse(404)

        ats_adapters.fetch_amazon_jobs(amazon_entry, target_region="Brazil", http_get=capture_amazon)
        self.assertTrue(any("country=BRA" in u for u in amazon_urls))
        amazon_urls.clear()
        ats_adapters.fetch_amazon_jobs(amazon_entry, target_region="United States", http_get=capture_amazon)
        self.assertTrue(any("country=USA" in u for u in amazon_urls))
        self.assertTrue(all(not allow_redir for _, _, _, allow_redir in calls))

    def test_is_ats_host_and_429_circuit_breaker(self) -> None:
        self.assertFalse(job_monitor.is_ats_host("workday", "other.wd1.myworkdayjobs.com"))
        self.assertTrue(job_monitor.is_ats_host("workday", "kyndryl.wd5.myworkdayjobs.com"))
        self.assertTrue(job_monitor.is_ats_host("recruitee", "acme.recruitee.com"))
        self.assertFalse(job_monitor.is_ats_host("recruitee", "a.b.recruitee.com"))
        self.assertTrue(job_monitor.is_ats_host("deel_careers", "www.deel.com"))
        self.assertTrue(job_monitor.is_ats_host("deel_careers", "jobs.deel.com"))
        self.assertFalse(job_monitor.is_ats_host("deel_careers", "evil.deel.com"))

        job_monitor.reset_host_circuit_breakers()
        self.addCleanup(job_monitor.reset_host_circuit_breakers)

        with (
            patch.object(job_monitor.time, "sleep"),
            patch.object(
                job_monitor._PUBLIC_CLIENT,
                "get",
                return_value=_FakeResponse(429),
            ) as mock_get,
            patch.object(
                job_monitor._PUBLIC_CLIENT,
                "post",
                return_value=_FakeResponse(429),
            ) as mock_post,
        ):
            for _ in range(job_monitor.MAX_CONSECUTIVE_429_PER_HOST):
                job_monitor.safe_get("https://api.lever.co/v0/postings/acme", ats="lever", max_retries=1)
            self.assertEqual(mock_get.call_count, job_monitor.MAX_CONSECUTIVE_429_PER_HOST)
            # Circuit is now open for api.lever.co; subsequent GET/POST calls skip network transport.
            blocked_get = job_monitor.safe_get("https://api.lever.co/v0/postings/other", ats="lever", max_retries=1)
            self.assertIsNone(blocked_get)
            self.assertEqual(mock_get.call_count, job_monitor.MAX_CONSECUTIVE_429_PER_HOST)

            for _ in range(job_monitor.MAX_CONSECUTIVE_429_PER_HOST):
                job_monitor.safe_post(
                    "https://apply.workable.com/api/v3/accounts/acme/jobs",
                    json_body={},
                    ats="workable",
                    max_retries=1,
                )
            self.assertEqual(mock_post.call_count, job_monitor.MAX_CONSECUTIVE_429_PER_HOST)
            blocked_post = job_monitor.safe_post(
                "https://apply.workable.com/api/v3/accounts/other/jobs",
                json_body={},
                ats="workable",
                max_retries=1,
            )
            self.assertIsNone(blocked_post)
            self.assertEqual(mock_post.call_count, job_monitor.MAX_CONSECUTIVE_429_PER_HOST)

        job_monitor.reset_host_circuit_breakers()
        self.assertEqual(job_monitor._CIRCUIT_OPEN_HOSTS, set())


class BoardHealthAndRelocationTests(unittest.TestCase):
    def test_stage_a_relocation_and_security_guards(self) -> None:
        self.assertFalse(board_health.official_domain_matches_company("127.0.0.1", "Acme"))
        self.assertFalse(board_health.official_domain_matches_company("boards.greenhouse.io", "Acme"))
        self.assertTrue(board_health.official_domain_matches_company("careers.acme.com", "Acme"))
        self.assertFalse(board_health.brand_matches_candidate("Acme", "jobs", "Acme Jobs"))
        self.assertFalse(board_health.brand_matches_candidate("Acme", "embed", "Acme Jobs"))
        self.assertFalse(board_health.brand_matches_candidate("Acme", "evilcorp", "Evil Corp"))
        self.assertTrue(board_health.brand_matches_candidate("Acme", "acmehq", "Acme Inc"))

        rotten = _sample_entry("lever", "acme", company="Acme", needs_relocation=True)

        def fake_get(url: str, **_kwargs: object) -> _FakeResponse:
            if "boards-api.greenhouse.io/v1/boards/acmecareers/jobs" in url:
                return _FakeResponse(200, json_data={"name": "Acme", "jobs": [{"id": 1}, {"id": 2}]})
            return _FakeResponse(404)

        relocated, ev = board_health.relocate_rotten_entry(
            rotten,
            existing_ids={rotten["id"]},
            http_get=fake_get,
            http_post=lambda *_a, **_kw: _FakeResponse(404),
            now=datetime(2026, 12, 15, 12, 0, tzinfo=UTC),
        )
        self.assertEqual(ev["action"], "relocated")
        self.assertEqual(relocated["id"], "greenhouse:acmecareers")
        self.assertEqual(relocated["relocated_from"], rotten["id"])
        self.assertTrue(ev["reason"].startswith("stage_a_greenhouse:"))

    def test_stage_b_relocation_rate_limit_preservation_quarantine_i18n_and_dry_run(self) -> None:
        rotten = _sample_entry("greenhouse", "acme-dead", company="Acme", needs_relocation=True)

        def stage_b_get(url: str, **_kwargs: object) -> _FakeResponse:
            if "www.bing.com/search" in url:
                return _FakeResponse(
                    200,
                    text=(
                        "<rss><channel><item><link>http://127.0.0.1/careers</link></item>"
                        "<item><link>https://acme.com/careers</link></item></channel></rss>"
                    ),
                )
            if url == "https://acme.com/careers":
                return _FakeResponse(
                    200,
                    text='<a href="https://jobs.ashbyhq.com/jobs">bad</a>'
                    '<a href="https://jobs.ashbyhq.com/acme">Apply</a>',
                )
            if "api.ashbyhq.com/posting-api/job-board/acme" in url:
                return _FakeResponse(200, json_data={"jobs": [{"title": "SRE"}]})
            return _FakeResponse(404)

        relocated, ev = board_health.relocate_rotten_entry(
            rotten,
            existing_ids={rotten["id"]},
            http_get=stage_b_get,
            http_post=lambda *_a, **_kw: _FakeResponse(404),
            robots_allow=lambda _u, _h: True,
            now=datetime(2026, 12, 15, 12, 0, tzinfo=UTC),
        )
        self.assertEqual(ev["action"], "relocated")
        self.assertEqual(relocated["id"], "ashby:acme")
        self.assertTrue(ev["reason"].startswith("stage_b_ashby:"))

        # HTTP 429 preserves board without quarantining.
        preserved, ev_429 = board_health.relocate_rotten_entry(
            rotten,
            existing_ids={rotten["id"]},
            http_get=lambda *_a, **_kw: _FakeResponse(429),
            http_post=lambda *_a, **_kw: _FakeResponse(429),
            now=datetime(2026, 12, 15, 12, 0, tzinfo=UTC),
        )
        self.assertEqual(ev_429["action"], "rate_limited")
        self.assertEqual(preserved["status"], "active")
        self.assertEqual(preserved["consecutive_rate_limits"], 1)

        # Unrecoverable 404 transitions to 30-day quarantine.
        now = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
        quarantined, ev_q = board_health.relocate_rotten_entry(
            rotten,
            existing_ids={rotten["id"]},
            http_get=lambda *_a, **_kw: _FakeResponse(404),
            http_post=lambda *_a, **_kw: _FakeResponse(404),
            now=now,
        )
        self.assertEqual(ev_q["action"], "quarantined")
        self.assertEqual(quarantined["status"], "quarantined")
        self.assertEqual(quarantined["next_recheck_at"], (now + timedelta(days=30)).isoformat())

        report: board_health.HealthSweepReport = {
            "schema_version": 1,
            "checked_at": now.isoformat(),
            "checked_count": 3,
            "recovered_count": 1,
            "relocated_count": 1,
            "quarantined_count": 1,
            "rate_limited_count": 0,
            "skipped_budget_count": 0,
            "active_count": 500,
            "total_quarantined": 1,
            "events": [ev_q],
        }
        for locale, md_head, tg_snippet in (
            ("en-US", "Catalog Board Health", "500 active"),
            ("pt-BR", "Auto-Relocação do Catálogo", "500 ativos"),
            ("es-MX", "Autorreubicación del Catálogo", "500 activos"),
        ):
            md_lines = board_health.format_health_markdown(report, locale=locale)
            self.assertTrue(any(md_head in line for line in md_lines))
            self.assertIn(tg_snippet, board_health.format_health_telegram(report, locale=locale))

        # Dry-run isolates writes to a temporary workspace so live catalog stays identical.
        root = Path(self.enterContext(TemporaryDirectory(prefix="tmp_dryrun_", dir=REPO)))
        live_cat = root / "company_catalog.json"
        live_rep = root / "board_health_report.json"
        company_catalog.save_catalog([rotten], path=live_cat, now=now)
        original_bytes = live_cat.read_bytes()

        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(board_health, "_default_get", return_value=_FakeResponse(404)),
            patch.object(board_health, "_default_post", return_value=_FakeResponse(404)),
        ):
            sweep = job_monitor.run_health_check(dry_run=True, catalog_path=live_cat, report_path=live_rep, now=now)
        self.assertEqual(sweep["quarantined_count"], 1)
        self.assertEqual(live_cat.read_bytes(), original_bytes)
        self.assertFalse(live_rep.exists())


class SecurityGuardsAndWorkflowContractsTests(unittest.TestCase):
    def test_new_runners_fail_closed_when_github_private_status_unconfirmed(self) -> None:
        with (
            patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}, clear=True),
            patch.object(job_monitor.cfg, "load_runtime_profile") as load_prof,
            patch.object(board_health, "run_health_and_relocation_sweep") as sweep_fn,
        ):
            with self.assertRaises(SystemExit) as exc1:
                job_monitor.run_ingest_batch(batch_index=1, batch_total=6)
            self.assertEqual(exc1.exception.code, 2)

            with self.assertRaises(SystemExit) as exc2:
                job_monitor.run_dispatch()
            self.assertEqual(exc2.exception.code, 2)

            with self.assertRaises(SystemExit) as exc3:
                job_monitor.run_health_check()
            self.assertEqual(exc3.exception.code, 2)

            load_prof.assert_not_called()
            sweep_fn.assert_not_called()

    def test_commit_state_enforces_private_repo_guard_on_batch_staging_and_allows_catalog(self) -> None:
        state_mod = _load_state_persistence_helper()
        helper = state_mod.CommitStateTests(
            methodName="test_private_export_requires_private_event_and_live_verification"
        )
        helper.setUp()
        self.addCleanup(helper.doCleanups)

        staging_rel = "state/batch_staging.json"
        helper.write(
            "local",
            staging_rel,
            {"schema_version": 1, "updated_at": "2026-12-15T12:00:00+00:00", "cycles": {}},
        )
        for private_flag, verified_flag in ((False, False), (True, False), (True, True)):
            with self.subTest(private=private_flag, verified=verified_flag):
                helper.event.write_text(json.dumps({
                    "repository": {
                        "full_name": "example/radar",
                        "default_branch": "release/radar",
                        "private": private_flag,
                    }
                }))
                result = helper.run_script(staging_rel, verified_private=verified_flag)
                self.assertEqual(result.returncode == 0, private_flag and verified_flag, result.stderr)

        cat_rel = "state/company_catalog.json"
        rep_rel = "state/board_health_report.json"
        helper.write("local", cat_rel, {"schema_version": 1, "entries": []})
        helper.write("local", rep_rel, {"schema_version": 1, "checked_count": 0})
        res_public = helper.run_script(cat_rel, rep_rel, verified_private=False)
        self.assertEqual(res_public.returncode, 0, res_public.stderr)

    def test_workflows_preserve_cron_concurrency_and_guard_contracts(self) -> None:
        ingest_wf = (REPO / ".github/workflows/job_ingest_batches.yml").read_text(encoding="utf-8")
        monitor_wf = (REPO / ".github/workflows/job_monitor.yml").read_text(encoding="utf-8")
        audit_wf = (REPO / ".github/workflows/weekly_audit.yml").read_text(encoding="utf-8")

        self.assertEqual(len(re.findall(r"^\s*- cron:", ingest_wf, re.M)), 6)
        self.assertIn("permissions: {}", ingest_wf)
        self.assertIn("group: repo-state-writer", ingest_wf)
        self.assertIn("github.event.repository.private == true", ingest_wf)
        self.assertIn("state/batch_staging.json state/company_catalog.json", ingest_wf)

        self.assertEqual(re.findall(r"^\s*- cron:.*$", monitor_wf, re.M), ["    - cron: '17 12 * * *'"])
        self.assertIn("python job_monitor.py --mode dispatch-or-full", monitor_wf)
        self.assertIn("seen_jobs.json data/latest_matches.json state/batch_staging.json", monitor_wf)

        self.assertIn("    - cron: '30 11 * * 0'", audit_wf)
        self.assertIn("state/company_catalog.json", audit_wf)
        self.assertIn("state/board_health_report.json", audit_wf)


if __name__ == "__main__":
    unittest.main()
