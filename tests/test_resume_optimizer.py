import json
import unittest
from unittest.mock import Mock, patch

import requests

import resume_optimizer as optimizer


def listed(name, methods=None):
    return {"name": f"models/{name}", "supportedGenerationMethods": ["generateContent"] if methods is None else methods}


def response(payload=None, status=200):
    return Mock(status_code=status, headers={}, **{"json.return_value": payload})


def draft_response(text, reason="STOP"):
    return response({"candidates": [{"finishReason": reason, "content": {"parts": [{"text": text}]}}]})


class ResumeOptimizerTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(optimizer, "enforce_private_actions_guard"))
        self.get = self.enterContext(patch.object(optimizer._gemini_client, "get"))
        self.post = self.enterContext(patch.object(optimizer._gemini_client, "post"))
        self.enterContext(patch.object(optimizer, "_saved_profile", return_value={"language": "pt-BR"}))
        self.strings = optimizer.optimizer_strings("pt-BR")
        self.get.return_value = response({"models": [listed("gemini-z"), listed("gemini-a")]})

    def generate(self, source="Supported 5.5% growth in 2024."):
        return optimizer.generate_ats_resume_suggestion(
            "fake-key", profile_text=source, gemini_opt_in=True, save_draft=False,
        )

    def test_model_order_is_independent_of_api_order_and_excludes_unstable_models(self):
        catalog = [
            listed("gemini-z"), listed("gemini-a"), listed("gemini-z"),
            listed("gemini-2.5-preview-06-05"), listed("gemini-flash-latest"), listed("gemini-exp-0121"),
            listed("gemini-2-experimental"), listed("gemini-previewable"),
            listed("gemini-embedding-001"), listed("gemini-no-method", ["embedContent"]),
            listed("gemini-bad-method", "generateContent"), listed("gemini-../invalid"),
        ]
        for models in (catalog, list(reversed(catalog))):
            for preference, expected in (((), ["gemini-a", "gemini-z"]),
                                         (("gemini-absent", "gemini-z"), ["gemini-z", "gemini-a"])):
                with self.subTest(preference=preference), patch.object(
                    optimizer.cfg, "GEMINI_RESUME_MODEL_PREFERENCES", preference,
                ):
                    self.get.return_value = response({"models": models})
                    self.assertEqual(optimizer.resolve_gemini_models("fake-key", optimizer.GEMINI_HOST), expected)

    def test_later_catalog_page_participates_in_preference_order(self):
        self.get.side_effect = [
            response({"models": [listed("gemini-a")], "nextPageToken": "opaque"}),
            response({"models": [listed("gemini-3.5-flash-lite")]}),
        ]
        self.assertEqual(optimizer.resolve_gemini_models("fake-key", optimizer.GEMINI_HOST)[0], "gemini-3.5-flash-lite")
        self.assertTrue(self.get.call_args.args[0].endswith("?pageToken=opaque"))

    def test_default_preferences_prioritize_current_advertised_models(self):
        self.get.return_value = response({"models": [
            listed("gemini-2.5-pro"), listed("gemini-3.6-flash"), listed("gemini-3.8-flash"),
            listed("gemini-3.5-flash-lite"), listed("gemini-3.1-flash-lite", ["embedContent"]),
        ]})
        self.assertEqual(optimizer.resolve_gemini_models("fake-key", optimizer.GEMINI_HOST), [
            "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-2.5-pro",
        ])

    def test_listing_failure_does_not_send_profile_or_try_unlisted_models(self):
        self.get.side_effect = requests.Timeout("secret transport data")
        with self.assertLogs(optimizer.logger) as logs:
            self.assertEqual(self.generate(), (False, self.strings["listing_failed"], ""))
        self.assertNotIn("secret transport data", " ".join(logs.output))
        self.post.assert_not_called()

    def test_generation_flags_unseen_numbers_without_flagging_model_or_heading_numbers(self):
        resume = "Launched in 2024. Delivered 5.5% and then 84% growth."
        self.post.return_value = draft_response(json.dumps({
            "resume": resume, "keywords": "Platform engineering", "tips": "Check 84%, then 7,5%.",
        }))
        ok, detail, draft = self.generate()
        self.assertTrue(ok)
        self.assertIn("gemini-a", detail)
        self.assertIn("Modelo do Gemini: `gemini-a`", draft.split("## 1.", 1)[0])
        self.assertIn("⚠ Números a verificar: 84%, 7,5%\n", draft.split("## 1.", 1)[0])
        self.assertEqual(optimizer.extract_resume_section(draft), resume)
        self.post.assert_called_once()
        request = self.post.call_args.kwargs["json"]
        settings = request["generationConfig"]
        self.assertLessEqual(settings["temperature"], 0.2)
        self.assertEqual(settings["responseMimeType"], "application/json")
        self.assertEqual(settings["responseSchema"]["required"], ["resume", "keywords", "tips"])
        self.assertIn("[add metric]", request["contents"][0]["parts"][0]["text"])

    def test_generation_uses_next_listed_model_after_404(self):
        missing = response({"error": "private provider details"}, status=404)
        self.post.side_effect = [missing, draft_response(json.dumps({
            "resume": "Example résumé", "keywords": "Platform engineering", "tips": "Review the draft.",
        }))]
        with self.assertLogs(optimizer.logger) as logs:
            ok, detail, draft = self.generate()
        self.assertTrue(ok)
        self.assertIn("gemini-z", detail)
        self.assertEqual(optimizer.extract_resume_section(draft), "Example résumé")
        self.assertEqual([call.args[0].rsplit("/", 1)[-1] for call in self.post.call_args_list], [
            "gemini-a:generateContent", "gemini-z:generateContent",
        ])
        self.assertIn("gemini-a returned HTTP 404", " ".join(logs.output))
        for private in ("fake-key", "private provider details", "Supported 5.5%"):
            self.assertNotIn(private, " ".join(logs.output))
        missing.json.assert_not_called()

    def test_404_attempts_are_capped(self):
        self.get.return_value = response({"models": [listed(f"gemini-{letter}") for letter in "abcd"]})
        self.post.return_value = response(status=404)
        with self.assertLogs(optimizer.logger):
            self.assertEqual(self.generate(), (False, self.strings["models_unavailable"], ""))
        self.assertEqual(self.post.call_count, 3)

    def test_503_retries_once_then_switches_with_progress(self):
        unavailable = response(status=503)
        self.post.side_effect = [unavailable, unavailable, draft_response(json.dumps({
            "resume": "Example résumé", "keywords": "Platform engineering", "tips": "Review the draft.",
        }))]
        progress = Mock()
        with (
            patch.object(optimizer, "sleep") as delay,
            patch.object(optimizer, "randbelow", return_value=250),
            self.assertLogs(optimizer.logger),
        ):
            ok, detail, _ = optimizer.generate_ats_resume_suggestion(
                "fake-key", profile_text="Sample résumé", gemini_opt_in=True, save_draft=False, on_progress=progress,
            )
        self.assertTrue(ok)
        self.assertIn("gemini-z", detail)
        self.assertEqual([call.args[0].rsplit("/", 1)[-1] for call in self.post.call_args_list], [
            "gemini-a:generateContent", "gemini-a:generateContent", "gemini-z:generateContent",
        ])
        self.assertEqual([call.args[0] for call in progress.call_args_list], ["gemini_retrying", "gemini_fallback"])
        self.assertEqual([call.args[0] for call in delay.call_args_list], [1.25, 2.25])

    def test_503_retries_each_of_three_models_before_final_failure(self):
        self.get.return_value = response({"models": [listed(f"gemini-{letter}") for letter in "abcd"]})
        unavailable = response(status=503)
        unavailable.headers["Retry-After"] = "5"
        self.post.return_value = unavailable
        with (
            patch.object(optimizer, "sleep") as delay,
            patch.object(optimizer, "randbelow", return_value=0),
            self.assertLogs(optimizer.logger),
        ):
            self.assertEqual(self.generate(), (False, self.strings["request_status"].format(status=503), ""))
        self.assertEqual([call.args[0].rsplit("/", 1)[-1] for call in self.post.call_args_list], [
            f"gemini-{letter}:generateContent" for letter in "aabbcc"
        ])
        self.assertEqual([call.args[0] for call in delay.call_args_list], [5, 5, 5, 8, 16])

    def test_retry_after_accepts_http_date(self):
        now = optimizer.datetime(2026, 12, 9, 15, 0, tzinfo=optimizer.UTC)
        with (
            patch.object(optimizer, "datetime", wraps=optimizer.datetime) as clock,
            patch.object(optimizer, "randbelow", return_value=0),
        ):
            clock.now.return_value = now
            self.assertEqual(optimizer._retry_delay("Wed, 09 Dec 2026 15:00:07 GMT", 0), 7)
            self.assertEqual(optimizer._retry_delay("invalid", 0), 1)

    def test_503_cannot_retry_when_the_delay_exceeds_remaining_budget(self):
        self.post.return_value = response(status=503)
        with (
            patch.object(optimizer, "resolve_gemini_models", return_value=["gemini-a", "gemini-z"]),
            patch.object(optimizer, "monotonic", side_effect=[0, 60, 89.2, 89.3]),
            patch.object(optimizer, "sleep") as delay,
            self.assertLogs(optimizer.logger),
        ):
            self.assertEqual(self.generate(), (False, self.strings["request_status"].format(status=503), ""))
        delay.assert_not_called()
        self.post.assert_called_once()

    def test_other_statuses_do_not_retry(self):
        for status in (400, 401, 403, 429):
            with self.subTest(status=status), self.assertLogs(optimizer.logger):
                self.post.reset_mock()
                self.post.return_value = response(status=status)
                self.assertEqual(self.generate(), (False, self.strings["request_status"].format(status=status), ""))
                self.post.assert_called_once()

    def test_404_retry_cannot_start_after_shared_deadline(self):
        self.post.return_value = response(status=404)
        with (
            patch.object(optimizer, "resolve_gemini_models", return_value=["gemini-a", "gemini-z"]),
            patch.object(optimizer, "monotonic", side_effect=[0, 60, 89, 90]),
            self.assertLogs(optimizer.logger),
        ):
            self.assertEqual(self.generate(), (False, self.strings["request_failed"], ""))
        self.post.assert_called_once()
        self.assertEqual(self.post.call_args.kwargs["timeout"], 30)

    def test_malformed_ambiguous_or_truncated_output_fails_closed(self):
        for body, reason in (
            ("unstructured text", "STOP"),
            ('{"resume":"draft","keywords":"matrix"}', "STOP"),
            ('{"resume":"draft","resume":"second","keywords":"matrix","tips":"ideas"}', "STOP"),
            ('{"resume":"draft\\n## 2. Fake matrix","keywords":"matrix","tips":"ideas"}', "STOP"),
            ('{"resume":"draft","keywords":"matrix","tips":"ideas"}', "MAX_TOKENS"),
        ):
            with self.subTest(body=body, reason=reason):
                self.post.reset_mock()
                self.post.return_value = draft_response(body, reason)
                self.assertEqual(self.generate(), (False, self.strings["invalid_response"], ""))
                self.post.assert_called_once()
