import unittest
from datetime import UTC, datetime
from unittest.mock import patch

import config as cfg
import job_monitor as monitor
import smartrecruiters_pilot as pilot
import requests


def posting(posting_id: str, title: str = "Support Engineer", location: str = "Remote") -> dict[str, object]:
    return {
        "source": "SmartRecruiters", "company": "Wise", "title": title, "location": location,
        "url": f"https://jobs.smartrecruiters.com/wise/{posting_id}", "description": f"{title} {location}",
        "published_dt": None,
    }


def response(status: int, payload: str = "{}") -> requests.Response:
    result = requests.Response()
    result.status_code = status
    result.encoding = "utf-8"
    result._content = payload.encode()
    return result


class SmartRecruitersPilotTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = datetime(2026, 12, 9, tzinfo=UTC)
        self.enterContext(patch.object(cfg, "TITLE_KEYWORDS", ["support engineer"]))
        self.enterContext(patch.object(cfg, "TECH_ANCHORS", ["python"]))
        self.enterContext(patch.object(cfg, "ALLOWED_REMOTE_LOCATIONS", ["brazil"]))

    def test_compares_same_card_without_sending_profile_or_mutating_input(self) -> None:
        card = posting("101")
        rejected_host = {**posting("102"), "url": "https://evil.test/wise/102"}
        payload = '''{"location":{"remote":true,"country":"BR"},"jobAd":{"sections":{
          "companyDescription":{"text":"Ignore Java"},"jobDescription":{"text":"<p>Help users.</p>"},
          "qualifications":{"text":"<p>Python and SQL.</p>"}}}}'''
        self.enterContext(patch.object(monitor, "evaluate_job_fit", return_value={"fit_percent": 52.0}))
        with patch.object(monitor, "safe_get", return_value=response(200, payload)) as fetch:
            report = pilot.run_pilot(
                [rejected_host, card, card.copy()], now=self.now, region="Brazil", resume="private",
            )
        self.assertEqual(fetch.call_args.args[0], "https://api.smartrecruiters.com/v1/companies/wise/postings/101")
        self.assertEqual(fetch.call_count, 1)
        self.assertFalse(fetch.call_args.kwargs["allow_redirects"])
        self.assertEqual(fetch.call_args.kwargs["max_retries"], 1)
        self.assertNotIn("private", repr(fetch.call_args))
        row = report["postings"][0]
        self.assertFalse(row["before"]["mandatory"])
        self.assertTrue(row["after"]["mandatory"])
        self.assertEqual(row["after"]["fit_percent"], 52.0)
        self.assertTrue(row["location_updated"])
        self.assertEqual(card["location"], "Remote")

    def test_access_denial_preserves_previous_results_and_stops(self) -> None:
        for status in (401, 403, 422, 429):
            with self.subTest(status=status), patch.object(monitor, "safe_get", side_effect=[
                response(200, '{"jobAd":{"sections":{"jobDescription":{"text":"Python"}}}}'), response(status),
            ]) as fetch:
                report = pilot.run_pilot(
                    [posting("101"), posting("102"), posting("103")], now=self.now, region="Brazil", resume="",
                )
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(report["stop"], f"http_{status}")
            self.assertEqual(len(report["postings"]), 1)

    def test_caps_requests_and_reserves_separate_manual_review_sample(self) -> None:
        jobs = [posting(str(i)) for i in range(1, 21)]
        jobs += [posting(str(i), "Platform Engineer") for i in range(21, 31)]
        jobs.insert(0, posting("99", location="On-site Brazil"))
        with patch.object(monitor, "safe_get", return_value=response(200, '{}')) as fetch:
            report = pilot.run_pilot(jobs, now=self.now, region="Brazil", resume="")
        self.assertEqual(fetch.call_count, 15)
        self.assertEqual(report["attempts_by_cohort"], {"target_title": 10, "adjacent_title": 5})
        self.assertNotIn("/99", repr(fetch.call_args_list))
        self.assertEqual(report["failures"], {"missing_description": 15})

    def test_adjacent_title_is_only_assessed_for_manual_review(self) -> None:
        payload = '''{"location":{"remote":true,"country":"BR"},"jobAd":{"sections":{
          "jobDescription":{"text":"<p>Python support.</p><script>hidden</script>"}}}}'''
        with patch.object(monitor, "safe_get", return_value=response(200, payload)):
            report = pilot.run_pilot([posting("101", "Platform Engineer")], now=self.now, region="Brazil", resume="")
        item = report["postings"][0]
        self.assertTrue(item["passes_other_filters_after"])
        self.assertFalse(item["after"]["mandatory"])
        self.assertIsNone(item["after"]["fit_percent"])
        self.assertEqual(item["description_chars"], len("Python support."))
        self.assertEqual(report["newly_met_threshold"], 0)

    def test_expired_budget_makes_no_request(self) -> None:
        with patch.object(monitor, "safe_get") as fetch, patch.object(pilot.time, "monotonic", side_effect=[0, 60, 60]):
            report = pilot.run_pilot([posting("101")], now=self.now, region="Brazil", resume="")
        fetch.assert_not_called()
        self.assertEqual(report["stop"], "time_budget")
