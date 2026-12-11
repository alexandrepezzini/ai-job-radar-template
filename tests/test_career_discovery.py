"""Offline synthetic tests for company discovery."""

import json
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import job_monitor as monitor
import weekly_audit as audit
from career_pages_registry import (
    DiscoveryOrigin, extract_schema_org_jobpostings, load_career_pages, new_page, record_outcome,
    safe_career_url, save_career_pages,
)
from job_monitor import SourceJobs
from matches_export import read_snapshot, write_audit
from weekly_audit import connection_companies, promote_companies


class CareerDiscoveryTests(unittest.TestCase):
    def test_extract(self) -> None:
        url = "https://fictional.example/careers"
        job = {
            "@type": "JobPosting", "title": "Python Engineer",
            "hiringOrganization": {"name": "Fictional Labs"},
            "jobLocationType": "TELECOMMUTE", "url": "/jobs/42",
            "description": "<p>Build tools</p><script>discard me</script>", "datePosted": "2026-01-01",
        }
        for payload in (job, {"@graph": [job]}, [job]):
            with self.subTest(payload=payload):
                encoded = json.dumps(payload).replace("</", r"<\/")
                html = f'<script type="application/ld+json">{encoded}</script>'
                posting, = extract_schema_org_jobpostings(html, url)
                self.assertEqual(posting["location"], "Remote")
                self.assertEqual(posting["url"], "https://fictional.example/jobs/42")
                self.assertEqual(posting["description"], "Build tools")
                self.assertEqual(posting["datePosted"], "2026-01-01")
        self.assertEqual(extract_schema_org_jobpostings('<a href="/jobs/42">Job</a>', url), [])

    def test_cooldown(self) -> None:
        now = datetime(2026, 1, 1, tzinfo=UTC)
        page = new_page("Fictional Labs", "https://fictional.example/careers", "connections", now)
        for week in range(3):
            page = record_outcome(page, now + timedelta(weeks=week), 0)
        self.assertEqual(page["paused_until"], (now + timedelta(weeks=3)).isoformat())
        page = record_outcome(page, now + timedelta(weeks=3), 1)
        self.assertIsNone(page["paused_until"])
        self.assertEqual(page["consecutive_empty_or_failed"], 0)

    def test_privacy_and_unsafe_domains(self) -> None:
        self.assertEqual(connection_companies({
            "network_connections": {"Fictional Labs": 2, "Imaginary Person": {"email": "person@example.test"}},
        }), ["Fictional Labs"])
        for url in (
            "http://fictional.example/jobs", "https://127.0.0.1/jobs",
            "https://jobs.linkedin.com/jobs", "https://localhost/jobs",
        ):
            self.assertIsNone(safe_career_url(url))

    def test_promotion_budget_and_cap(self) -> None:
        now = datetime(2026, 1, 1, tzinfo=UTC)
        candidates: list[tuple[str, DiscoveryOrigin]] = [
            (f"Fictional {index}", "connections") for index in range(12)
        ]
        with (
            patch("weekly_audit._probe_company_board", side_effect=[("lever", "fictional0")] + [None] * 7) as ats,
            patch("weekly_audit.register_boards", return_value=["lever:fictional0"]),
            patch("weekly_audit._find_career_page", return_value="https://fictional.example/jobs") as direct,
        ):
            summary = promote_companies(candidates, [], set(), now)
            self.assertEqual(ats.call_count, 8)
            self.assertEqual(direct.call_count, 7)
            self.assertEqual(summary["ats"], ["Fictional 0"])
            self.assertEqual(summary["json_ld"], ["Fictional 1"])
        with patch("weekly_audit._probe_company_board") as probe:
            promote_companies(candidates, [], {f"other{index}" for index in range(150)}, now)
            probe.assert_not_called()

    def test_candidate_urls_are_filtered_before_fetch(self) -> None:
        with (
            patch.object(audit, "_bing_results", return_value=[
                ("Fictional", "https://fictional.linkedin.com/careers"),
                ("Fictional", "https://fictional.attacker.example/careers"),
                ("Fictional", "https://127.0.0.1/careers"),
                ("Fictional", "https://www.fictional.example/"),
            ]) as search,
            patch.object(audit.mv, "fetch_discovered_career_page", return_value=SourceJobs()) as fetch,
        ):
            self.assertIsNone(audit._find_career_page("Fictional"))
            search.assert_called_once_with('"Fictional" official careers')
            self.assertEqual([call.args[0] for call in fetch.call_args_list], [
                "https://www.fictional.example/careers", "https://www.fictional.example/jobs",
                "https://www.fictional.example/",
            ])

    def test_outbound_company_queries_exclude_contacts(self) -> None:
        profile = {
            "network_connections": {
                "Fictional": 4,
                "Imaginary Person": {"email": "imaginary@example.test", "company": "Also Fictional"},
            },
        }
        with (
            patch.object(audit, "_known_ats_boards", return_value={"lever": {"monitored"}}),
            patch.object(audit, "load_career_pages", return_value=[]),
            patch.object(audit.mv, "active_discovered_urls", return_value=iter(())),
            patch.object(audit, "_gemini_peers", return_value=[]) as gemini,
            patch.object(audit, "_probe_company_board", return_value=None),
            patch.object(audit, "_bing_results", return_value=[]) as search,
        ):
            audit._weekly_discovery(
                profile, [], now=datetime(2026, 1, 1, tzinfo=UTC), resume_text="",
                target_region=None, min_fit=40, board_hints={},
            )
            gemini.assert_called_once_with(["monitored"])
            self.assertEqual([call.args[0] for call in search.call_args_list], [
                '("monitored") similar companies competitors official websites',
                '"Fictional" official careers',
            ])

    def test_weekly_idempotence_and_daily_pause(self) -> None:
        now = datetime(2026, 1, 7, tzinfo=UTC)
        page = new_page("Fictional", "https://fictional.example/careers", "alike", now)
        first = record_outcome(page, now, 0)
        self.assertEqual(record_outcome(first, now + timedelta(days=1), 0), first)
        for week in (1, 2):
            first = record_outcome(first, now + timedelta(weeks=week), 0)
        since = now + timedelta(weeks=2)
        with (
            patch.object(monitor, "load_career_pages", return_value=[first]),
            patch.object(monitor.cfg, "ATS_BOARDS", {}),
        ):
            self.assertEqual(list(monitor.active_discovered_urls(since)), [])
            self.assertEqual(list(monitor.active_discovered_urls(since + timedelta(weeks=1))), [
                "https://fictional.example/careers",
            ])

    def test_registry_and_snapshot_round_trip(self) -> None:
        now = datetime(2026, 1, 1, tzinfo=UTC)
        page = new_page("Fictional", "https://fictional.example/careers", "alike", now)
        with TemporaryDirectory() as folder:
            registry = Path(folder) / "state" / "career_pages.json"
            self.assertEqual(load_career_pages(registry), [])
            save_career_pages([page], registry)
            self.assertEqual(load_career_pages(registry), [page])
            with self.assertRaises(ValueError):
                save_career_pages([page, page], registry)
            self.assertEqual(load_career_pages(registry), [page])

            snapshot = Path(folder) / "audit.json"
            write_audit(snapshot, [], [], now=now)
            self.assertNotIn("discovery", read_snapshot(snapshot, "audit"))
            summary = {"ats": [], "json_ld": ["Fictional"], "paused": []}
            write_audit(snapshot, [], [], now=now, discovery={
                "ats": [], "json_ld": ["Fictional"], "paused": [],
            })
            self.assertEqual(read_snapshot(snapshot, "audit")["discovery"], summary)
