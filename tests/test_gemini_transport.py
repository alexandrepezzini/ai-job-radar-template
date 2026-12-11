import unittest
from unittest.mock import mock_open, patch

import resume_optimizer as optimizer


class GeminiTransportTests(unittest.TestCase):
    def test_listing_uses_header_and_fixed_path(self):
        host = "generativelanguage.googleapis.com"
        with patch.object(optimizer._gemini_client, "get") as get:
            get.return_value.status_code = 200
            get.return_value.json.return_value = {
                "models": [{"name": "models/gemini-example-flash", "supportedGenerationMethods": ["generateContent"]}]
            }
            self.assertEqual(optimizer.resolve_gemini_models("example-value", host)[0], "gemini-example-flash")
        get.assert_called_once_with(
            f"https://{host}/v1beta/models",
            headers={"x-goog-api-key": "example-value"},
            allow_redirects=False,
            timeout=15,
        )

    def test_lookup_and_generation_share_one_deadline(self):
        now = 0.0
        page = {"models": [{"name": "models/gemini-fixture", "supportedGenerationMethods": ["generateContent"]}]}

        def list_page(*args, **kwargs):
            nonlocal now
            now += 14
            get.return_value.status_code = 200
            get.return_value.json.return_value = {**page, **({"nextPageToken": str(now)} if now < 70 else {})}
            return get.return_value

        with (
            patch.object(optimizer, "monotonic", side_effect=lambda: now),
            patch.object(optimizer, "enforce_private_actions_guard"),
            patch.object(optimizer._gemini_client, "get", side_effect=list_page) as get,
            patch.object(optimizer._gemini_client, "post") as post,
        ):
            post.return_value.status_code = 400
            optimizer.generate_ats_resume_suggestion(
                "example-value", profile_text="Sample résumé", gemini_opt_in=True, locale="en-US",
            )
        self.assertEqual(get.call_count, 5)
        self.assertEqual(post.call_args.kwargs["timeout"], 20)

    def test_expired_budget_prevents_generation(self):
        with (
            patch.object(optimizer, "monotonic", side_effect=[100.0, 190.0]),
            patch.object(optimizer, "enforce_private_actions_guard"),
            patch.object(optimizer, "resolve_gemini_models", return_value=["gemini-fixture"]) as resolve,
            patch.object(optimizer._gemini_client, "post") as post,
            self.assertLogs("resume_optimizer", level="WARNING"),
        ):
            result = optimizer.generate_ats_resume_suggestion(
                "example-value", profile_text="Sample résumé", gemini_opt_in=True, locale="es-MX",
            )
        self.assertEqual(result, (False, optimizer.optimizer_strings("es-MX")["request_failed"], ""))
        self.assertEqual(resolve.call_args.kwargs["deadline"], 190.0)
        post.assert_not_called()

    def test_generation_uses_header_and_reports_only_status(self):
        with (
            patch.object(optimizer, "enforce_private_actions_guard"),
            patch.object(optimizer, "saved_gemini_consent", return_value=True),
            patch("builtins.open", mock_open(read_data="Example resume")),
            patch.object(optimizer, "resolve_gemini_models", return_value=["gemini-example"]),
            patch.object(optimizer._gemini_client, "post") as post,
        ):
            post.return_value.status_code = 400
            ok, reason, text = optimizer.generate_ats_resume_suggestion("example-value")
        self.assertEqual((ok, text), (False, ""))
        self.assertEqual(reason, "The Gemini request failed (HTTP 400). No draft was generated.")
        self.assertEqual(post.call_args.args[0], "https://generativelanguage.googleapis.com/v1beta/models/"
                         "gemini-example:generateContent")
        self.assertEqual(post.call_args.kwargs["headers"], {"x-goog-api-key": "example-value"})
        self.assertIs(post.call_args.kwargs["allow_redirects"], False)
        post.return_value.json.assert_not_called()
