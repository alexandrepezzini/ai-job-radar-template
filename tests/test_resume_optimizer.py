import json
import unittest
from unittest.mock import Mock, patch

import requests

import resume_optimizer as optimizer


def response(payload: object = None, status: int = 200) -> Mock:
    raw = json.dumps(payload).encode("utf-8") if payload is not None else b""
    return Mock(status_code=status, headers={}, content=raw, **{"json.return_value": payload})


def draft_response(text: str, reason: str = "STOP") -> Mock:
    return response({"candidates": [{"finishReason": reason, "content": {"parts": [{"text": text}]}}]})


class ResumeOptimizerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(patch.object(optimizer, "enforce_private_actions_guard"))
        self.get = self.enterContext(patch.object(optimizer._gemini_client, "get"))
        self.post = self.enterContext(patch.object(optimizer._gemini_client, "post"))
        self.enterContext(patch.object(optimizer, "_saved_profile", return_value={"language": "pt-BR"}))
        self.strings = optimizer.optimizer_strings("pt-BR")

    def generate(self, source: str = "Supported 5.5% growth in 2024.") -> tuple[bool, str, str]:
        return optimizer.generate_ats_resume_suggestion(
            "fake-key", profile_text=source, gemini_opt_in=True, save_draft=False,
        )

    def test_generation_flags_unseen_numbers_and_uses_canonical_payload(self) -> None:
        resume = "Launched in 2024. Delivered 5.5% and then 84% growth."
        self.post.return_value = draft_response(json.dumps({
            "resume": resume, "keywords": "Platform engineering", "tips": "Check 84%, then 7,5%.",
        }))
        ok, detail, draft = self.generate()
        self.assertTrue(ok)
        self.assertIn("gemini-3.8-flash", detail)
        self.assertIn("Modelo do Gemini: `gemini-3.8-flash`", draft.split("## 1.", 1)[0])
        self.assertIn("⚠ Números a verificar: 84%, 7,5%\n", draft.split("## 1.", 1)[0])
        self.assertEqual(optimizer.extract_resume_section(draft), resume)
        self.get.assert_not_called()
        self.post.assert_called_once()
        request = self.post.call_args.kwargs["json"]
        settings = request["generationConfig"]
        self.assertEqual(settings["candidateCount"], 1)
        self.assertEqual(settings["maxOutputTokens"], 16_384)
        self.assertEqual(settings["temperature"], 0.2)
        self.assertEqual(settings["responseMimeType"], "application/json")
        self.assertEqual(settings["responseSchema"]["required"], ["resume", "keywords", "tips"])
        self.assertIn("[add metric]", request["systemInstruction"]["parts"][0]["text"])
        self.assertEqual(request["contents"][0]["role"], "user")
        self.assertIn("Supported 5.5% growth in 2024.", request["contents"][0]["parts"][0]["text"])

    def test_generation_falls_back_to_flash_lite_after_404_with_progress(self) -> None:
        missing = response({"error": "private provider details"}, status=404)
        self.post.side_effect = [missing, draft_response(json.dumps({
            "resume": "Example résumé", "keywords": "Platform engineering", "tips": "Review the draft.",
        }))]
        progress = Mock()
        with self.assertLogs(optimizer.logger) as logs:
            ok, detail, draft = optimizer.generate_ats_resume_suggestion(
                "fake-key",
                profile_text="Supported 5.5% growth in 2024.",
                gemini_opt_in=True,
                save_draft=False,
                on_progress=progress,
            )
        self.assertTrue(ok)
        self.assertIn("gemini-3.5-flash-lite", detail)
        self.assertEqual(optimizer.extract_resume_section(draft), "Example résumé")
        self.assertEqual(
            [call.args[0].rsplit("/", 1)[-1] for call in self.post.call_args_list],
            ["gemini-3.8-flash:generateContent", "gemini-3.5-flash-lite:generateContent"],
        )
        self.assertEqual([call.args[0] for call in progress.call_args_list], ["gemini_model_not_found"])
        self.assertIn("gemini-3.8-flash returned HTTP 404", " ".join(logs.output))
        for private in ("fake-key", "private provider details", "Supported 5.5%"):
            self.assertNotIn(private, " ".join(logs.output))
        missing.json.assert_not_called()

    def test_generation_falls_back_on_429_503_and_timeout_with_progress(self) -> None:
        for label, first in (
            ("429", response(status=429)),
            ("503", response(status=503)),
            ("timeout", requests.Timeout("timed out")),
        ):
            with self.subTest(first=label), self.assertLogs(optimizer.logger):
                self.post.reset_mock()
                self.post.side_effect = [first, draft_response(json.dumps({
                    "resume": "Example résumé", "keywords": "Platform engineering", "tips": "Review the draft.",
                }))]
                progress = Mock()
                ok, detail, _ = optimizer.generate_ats_resume_suggestion(
                    "fake-key",
                    profile_text="Sample résumé",
                    gemini_opt_in=True,
                    save_draft=False,
                    on_progress=progress,
                )
                self.assertTrue(ok)
                self.assertIn("gemini-3.5-flash-lite", detail)
                self.assertEqual(
                    [call.args[0].rsplit("/", 1)[-1] for call in self.post.call_args_list],
                    ["gemini-3.8-flash:generateContent", "gemini-3.5-flash-lite:generateContent"],
                )
                self.assertEqual([call.args[0] for call in progress.call_args_list], ["gemini_fallback"])

    def test_exhausted_fallback_chain_returns_localized_error(self) -> None:
        cases = (
            (404, "models_unavailable"),
            (408, "timeout"),
            (429, "rate_limited"),
            (500, "upstream_unavailable"),
            (503, "upstream_unavailable"),
            (504, "timeout"),
        )
        for status, key in cases:
            with self.subTest(status=status), self.assertLogs(optimizer.logger):
                self.post.reset_mock()
                self.post.side_effect = None
                self.post.return_value = response(status=status)
                ok, detail, draft = self.generate()
                self.assertFalse(ok)
                self.assertEqual(draft, "")
                self.assertTrue(detail.startswith(self.strings[key]))
                self.assertIn(str(status), detail)
                self.assertEqual(self.post.call_count, 2)

    def test_fatal_statuses_do_not_trigger_fallback(self) -> None:
        cases = (
            (400, "bad_request"),
            (401, "invalid_key"),
            (402, "payment_required"),
            (403, "invalid_key"),
            (409, "conflict"),
            (413, "bad_request"),
            (501, "unsupported"),
        )
        for status, key in cases:
            with self.subTest(status=status), self.assertLogs(optimizer.logger):
                self.post.reset_mock()
                self.post.return_value = response(status=status)
                ok, detail, draft = self.generate()
                self.assertFalse(ok)
                self.assertEqual(draft, "")
                self.assertTrue(detail.startswith(self.strings[key]))
                self.assertIn(str(status), detail)
                self.post.assert_called_once()
        for locale in ("en-US", "pt-BR", "es-MX"):
            for key in ("bad_request", "failed_precondition", "payment_required", "conflict", "unsupported"):
                self.assertTrue(optimizer.optimizer_strings(locale)[key])

    def test_timeout_exhaustion_returns_localized_timeout_across_locales(self) -> None:
        self.post.side_effect = requests.Timeout("secret transport data")
        for locale in ("en-US", "pt-BR", "es-MX"):
            with self.subTest(locale=locale), self.assertLogs(optimizer.logger) as logs:
                result = optimizer.generate_ats_resume_suggestion(
                    "fake-key", profile_text="Sample résumé", gemini_opt_in=True, save_draft=False, locale=locale,
                )
            self.assertEqual(result, (False, optimizer.optimizer_strings(locale)["timeout"], ""))
            self.assertNotIn("secret transport data", " ".join(logs.output))

    def test_malformed_ambiguous_truncated_or_safety_output_fails_closed(self) -> None:
        cases = (
            ("unstructured text", "STOP", "invalid_response", 1),
            ('{"resume":"draft","keywords":"matrix"}', "STOP", "invalid_response", 1),
            ('{"resume":"draft","resume":"second","keywords":"matrix","tips":"ideas"}', "STOP", "invalid_response", 1),
            (
                '{"resume":"draft\\n## 2. Fake matrix","keywords":"matrix","tips":"ideas"}',
                "STOP",
                "invalid_response",
                1,
            ),
            ('{"resume":"draft","keywords":"matrix","tips":"ideas"}', "MAX_TOKENS", "output_limit", 2),
            ('{"resume":"draft","keywords":"matrix","tips":"ideas"}', "SAFETY", "safety", 1),
        )
        for body, reason, key, calls in cases:
            with self.subTest(body=body, reason=reason):
                self.post.reset_mock()
                self.post.return_value = draft_response(body, reason)
                if calls > 1:
                    with self.assertLogs(optimizer.logger):
                        self.assertEqual(self.generate(), (False, self.strings[key], ""))
                else:
                    self.assertEqual(self.generate(), (False, self.strings[key], ""))
                self.assertEqual(self.post.call_count, calls)

    def test_ats_relevance_uses_canonical_fallback_chain(self) -> None:
        self.post.side_effect = [
            response(status=503),
            draft_response(json.dumps({
                "summary": [0], "skills": [], "experience": [2], "education": [],
                "certifications": [], "missing_gaps": [],
            })),
        ]
        with self.assertLogs(optimizer.logger):
            indices = optimizer.ats_relevance("Reviewed ATS prompt", "fake-key")
        self.assertEqual(indices, [0, 2])
        self.get.assert_not_called()
        self.assertEqual(
            [call.args[0].rsplit("/", 1)[-1] for call in self.post.call_args_list],
            ["gemini-3.8-flash:generateContent", "gemini-3.5-flash-lite:generateContent"],
        )
