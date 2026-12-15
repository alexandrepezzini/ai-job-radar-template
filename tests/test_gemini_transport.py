import json
import re
import unittest
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import Mock, mock_open, patch

import requests

import resume_optimizer as optimizer
from outbound_https import OutboundPolicyError


def _gemini_ok(data: object, *, finish_reason: str = "STOP", parts: list[dict[str, object]] | None = None) -> Mock:
    body = data if isinstance(data, str) else json.dumps(data)
    content_parts = parts if parts is not None else [{"text": body}]
    payload = {"candidates": [{"finishReason": finish_reason, "content": {"parts": content_parts}}]}
    raw = json.dumps(payload).encode("utf-8")
    return Mock(status_code=200, headers={}, content=raw, **{"json.return_value": payload})


def _gemini_status(status: int, body: bytes = b'{"error":"provider details"}') -> Mock:
    return Mock(status_code=status, headers={}, content=body, **{"json.return_value": {"error": "provider details"}})


class GeminiTransportTests(unittest.TestCase):
    def test_python_contract_constants_match_browser_client(self) -> None:
        browser = (Path(__file__).resolve().parents[1] / "docs/profile-gemini.mjs").read_text(encoding="utf-8")
        models_match = re.search(r"const FALLBACK_MODELS = \[([^\]]+)\];", browser)
        deadline_match = re.search(r"const DEADLINE_MS = ([\d_]+);", browser)
        tokens_match = re.search(r"const MAX_OUTPUT_TOKENS = ([\d_]+);", browser)
        draft_match = re.search(r"const MAX_DRAFT = ([\d_]+);", browser)
        bytes_match = re.search(r"const MAX_DRAFT_RESPONSE_BYTES = (\d+)\s*\*\s*(\d+);", browser)
        if not (models_match and deadline_match and tokens_match and draft_match and bytes_match):
            self.fail("Missing expected constants in docs/profile-gemini.mjs")
        browser_models = tuple(re.findall(r"'([^']+)'", models_match.group(1)))
        self.assertEqual(optimizer.GEMINI_FALLBACK_MODELS, browser_models)
        self.assertEqual(optimizer.cfg.GEMINI_FALLBACK_MODELS, browser_models)
        self.assertEqual(optimizer.GEMINI_DEADLINE_SECONDS, int(deadline_match.group(1).replace("_", "")) / 1000)
        self.assertEqual(optimizer.GEMINI_MAX_OUTPUT_TOKENS, int(tokens_match.group(1).replace("_", "")))
        self.assertEqual(optimizer.GEMINI_MAX_TEXT_CHARS, int(draft_match.group(1).replace("_", "")))
        self.assertEqual(
            optimizer.GEMINI_MAX_RESPONSE_BYTES,
            int(bytes_match.group(1)) * int(bytes_match.group(2)),
        )

    def test_python_callers_delegate_to_shared_gemini_client(self) -> None:
        root = Path(__file__).resolve().parents[1]
        for filename in ("weekly_audit.py", "job_monitor.py", "web_setup.py"):
            self.assertNotIn("generativelanguage.googleapis.com", (root / filename).read_text(encoding="utf-8"))
        self.assertIn("request_gemini", (root / "weekly_audit.py").read_text(encoding="utf-8"))

    def test_request_gemini_sends_canonical_payload_and_headers_without_catalog_lookup(self) -> None:
        with (
            patch.object(optimizer._gemini_client, "get") as get,
            patch.object(optimizer._gemini_client, "post", return_value=_gemini_ok({"ok": True})) as post,
        ):
            result = optimizer.request_gemini(
                api_key="example-key",
                contents=[{"role": "user", "parts": [{"text": "fixture"}]}],
                system_instruction={"parts": [{"text": "system fixture"}]},
            )
        get.assert_not_called()
        self.assertEqual(result.model, "gemini-3.8-flash")
        self.assertEqual(result.data, {"ok": True})
        post.assert_called_once()
        url = post.call_args.args[0]
        kwargs = post.call_args.kwargs
        self.assertEqual(url, "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent")
        self.assertEqual(kwargs["headers"], {"x-goog-api-key": "example-key"})
        self.assertIs(kwargs["allow_redirects"], False)
        self.assertEqual(kwargs["timeout"], 30.0)
        self.assertEqual(
            kwargs["json"],
            {
                "contents": [{"role": "user", "parts": [{"text": "fixture"}]}],
                "systemInstruction": {"parts": [{"text": "system fixture"}]},
                "generationConfig": {
                    "candidateCount": 1,
                    "maxOutputTokens": 16_384,
                    "temperature": 0.2,
                    "responseMimeType": "application/json",
                },
            },
        )

    def test_request_gemini_falls_back_on_retryable_statuses_and_timeouts(self) -> None:
        for label, first_outcome in (
            ("404", _gemini_status(404)),
            ("429", _gemini_status(429)),
            ("500", _gemini_status(500)),
            ("503", _gemini_status(503)),
            ("timeout", requests.Timeout("timed out")),
            ("connection", requests.ConnectionError("reset")),
            ("max_tokens", _gemini_ok({"ok": True}, finish_reason="MAX_TOKENS")),
        ):
            clock = [100.0]
            outcomes: Iterator[Mock | Exception] = iter([first_outcome, _gemini_ok({"ok": True})])

            def fake_post(
                *args: object,
                _clock: list[float] = clock,
                _outcomes: Iterator[Mock | Exception] = outcomes,
                **kwargs: object,
            ) -> Mock:
                _clock[0] += 10.0
                outcome = next(_outcomes)
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome

            with (
                self.subTest(first_outcome=label),
                patch.object(optimizer, "monotonic", side_effect=lambda _clock=clock: _clock[0]),
                patch.object(optimizer._gemini_client, "post", side_effect=fake_post) as post,
                self.assertLogs("resume_optimizer", level="WARNING"),
            ):
                result = optimizer.request_gemini(
                    api_key="example-key",
                    contents=[{"role": "user", "parts": [{"text": "fixture"}]}],
                )
            self.assertEqual(result.model, "gemini-3.5-flash-lite")
            self.assertEqual(result.data, {"ok": True})
            self.assertEqual(
                [call.args[0].rsplit("/", 1)[-1] for call in post.call_args_list],
                ["gemini-3.8-flash:generateContent", "gemini-3.5-flash-lite:generateContent"],
            )
            self.assertEqual(post.call_args_list[0].kwargs["timeout"], 30.0)
            self.assertEqual(post.call_args_list[1].kwargs["timeout"], 50.0)

    def test_request_gemini_maps_status_codes_and_stops_on_fatal_statuses(self) -> None:
        cases = (
            (400, "bad_request", 1),
            (401, "invalid_key", 1),
            (402, "payment_required", 1),
            (403, "invalid_key", 1),
            (404, "model_unavailable", 2),
            (408, "timeout", 2),
            (409, "conflict", 1),
            (413, "bad_request", 1),
            (416, "bad_request", 1),
            (429, "rate_limited", 2),
            (499, "timeout", 1),
            (500, "upstream_unavailable", 2),
            (501, "unsupported", 1),
            (503, "upstream_unavailable", 2),
            (504, "timeout", 2),
        )
        for status, expected_reason, expected_calls in cases:
            with (
                self.subTest(status=status),
                patch.object(optimizer._gemini_client, "post", return_value=_gemini_status(status)) as post,
                self.assertLogs("resume_optimizer", level="WARNING"),
            ):
                with self.assertRaises(optimizer.GeminiRequestError) as ctx:
                    optimizer.request_gemini(
                        api_key="example-key",
                        contents=[{"role": "user", "parts": [{"text": "fixture"}]}],
                    )
                self.assertEqual(ctx.exception.reason, expected_reason)
                self.assertEqual(ctx.exception.status, status)
                self.assertEqual(post.call_count, expected_calls)

        precondition_400 = _gemini_status(
            400,
            json.dumps({"error": {"status": "FAILED_PRECONDITION", "message": "Billing disabled."}}).encode("utf-8"),
        )
        with (
            patch.object(optimizer._gemini_client, "post", return_value=precondition_400) as post,
            self.assertLogs("resume_optimizer", level="WARNING"),
        ):
            with self.assertRaises(optimizer.GeminiRequestError) as ctx:
                optimizer.request_gemini(
                    api_key="example-key",
                    contents=[{"role": "user", "parts": [{"text": "fixture"}]}],
                )
            self.assertEqual(ctx.exception.reason, "failed_precondition")
            self.assertEqual(ctx.exception.status, 400)
            post.assert_called_once()

        for block_reason in ("RECITATION", "PROHIBITED_CONTENT", "SPII", "BLOCKLIST", "LANGUAGE"):
            with (
                self.subTest(block_reason=block_reason),
                patch.object(
                    optimizer._gemini_client, "post", return_value=_gemini_ok({"ok": True}, finish_reason=block_reason),
                ),
            ):
                with self.assertRaises(optimizer.GeminiRequestError) as ctx:
                    optimizer.request_gemini(
                        api_key="example-key",
                        contents=[{"role": "user", "parts": [{"text": "fixture"}]}],
                    )
                self.assertEqual(ctx.exception.reason, "safety")

    def test_request_gemini_stops_on_outbound_policy_error(self) -> None:
        with (
            patch.object(optimizer._gemini_client, "post", side_effect=OutboundPolicyError("blocked")) as post,
            self.assertLogs("resume_optimizer", level="WARNING"),
        ):
            with self.assertRaises(optimizer.GeminiRequestError) as ctx:
                optimizer.request_gemini(
                    api_key="example-key",
                    contents=[{"role": "user", "parts": [{"text": "fixture"}]}],
                )
        self.assertEqual(ctx.exception.reason, "failed")
        post.assert_called_once()

    def test_request_gemini_rejects_safety_output_limit_key_reflection_and_oversized_response(self) -> None:
        key_400 = _gemini_status(
            400,
            json.dumps({
                "error": {"status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]},
            }).encode("utf-8"),
        )
        with (
            patch.object(optimizer._gemini_client, "post", return_value=key_400) as post,
            self.assertLogs("resume_optimizer", level="WARNING"),
        ):
            with self.assertRaises(optimizer.GeminiRequestError) as ctx:
                optimizer.request_gemini(
                    api_key="example-key",
                    contents=[{"role": "user", "parts": [{"text": "fixture"}]}],
                )
            self.assertEqual(ctx.exception.reason, "invalid_key")
            post.assert_called_once()

        with (
            patch.object(
                optimizer._gemini_client, "post", return_value=_gemini_ok({"ok": True}, finish_reason="MAX_TOKENS"),
            ) as post,
            self.assertLogs("resume_optimizer", level="WARNING"),
        ):
            with self.assertRaises(optimizer.GeminiRequestError) as ctx:
                optimizer.request_gemini(
                    api_key="example-key",
                    contents=[{"role": "user", "parts": [{"text": "fixture"}]}],
                )
            self.assertEqual(ctx.exception.reason, "outputLimit")
            self.assertEqual(post.call_count, 2)

        cases = (
            ("candidate_safety", _gemini_ok({"ok": True}, finish_reason="SAFETY"), "safety"),
            (
                "prompt_safety",
                Mock(status_code=200, headers={}, content=b"{}", **{"json.return_value": {
                    "promptFeedback": {"blockReason": "SAFETY"},
                }}),
                "safety",
            ),
            (
                "missing_finish_reason",
                Mock(status_code=200, headers={}, content=b"{}", **{"json.return_value": {
                    "candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}],
                }}),
                "bad_response",
            ),
            ("key_reflection", _gemini_ok({"leak": "example-key"}), "bad_response"),
            (
                "oversized_bytes",
                Mock(
                    status_code=200,
                    headers={},
                    content=b"x" * (optimizer.GEMINI_MAX_RESPONSE_BYTES + 1),
                    **{"json.return_value": {"candidates": []}},
                ),
                "bad_response",
            ),
            (
                "malformed_json",
                _gemini_ok("{"),
                "bad_response",
            ),
        )
        for label, reply, expected_reason in cases:
            with self.subTest(case=label), patch.object(optimizer._gemini_client, "post", return_value=reply) as post:
                with self.assertRaises(optimizer.GeminiRequestError) as ctx:
                    optimizer.request_gemini(
                        api_key="example-key",
                        contents=[{"role": "user", "parts": [{"text": "fixture"}]}],
                    )
                self.assertEqual(ctx.exception.reason, expected_reason)
                post.assert_called_once()

    def test_request_gemini_filters_thought_parts(self) -> None:
        reply = _gemini_ok(
            {"ok": True},
            parts=[{"thought": True, "text": "private reasoning"}, {"text": '{"ok": true}'}],
        )
        with patch.object(optimizer._gemini_client, "post", return_value=reply):
            result = optimizer.request_gemini(
                api_key="example-key",
                contents=[{"role": "user", "parts": [{"text": "fixture"}]}],
            )
        self.assertEqual(result.data, {"ok": True})

    def test_expired_budget_prevents_fallback_attempt(self) -> None:
        with (
            patch.object(optimizer, "monotonic", side_effect=[100.0, 100.0, 160.0]),
            patch.object(optimizer, "enforce_private_actions_guard"),
            patch.object(optimizer._gemini_client, "post", return_value=_gemini_status(503)) as post,
            self.assertLogs("resume_optimizer", level="WARNING"),
        ):
            result = optimizer.generate_ats_resume_suggestion(
                "example-value", profile_text="Sample résumé", gemini_opt_in=True, locale="es-MX",
            )
        self.assertEqual(result, (False, optimizer.optimizer_strings("es-MX")["timeout"], ""))
        post.assert_called_once()

    def test_generation_uses_header_and_reports_only_status_on_400(self) -> None:
        with (
            patch.object(optimizer, "enforce_private_actions_guard"),
            patch.object(optimizer, "saved_gemini_consent", return_value=True),
            patch("builtins.open", mock_open(read_data="Example resume")),
            patch.object(optimizer._gemini_client, "post", return_value=_gemini_status(400)) as post,
            self.assertLogs("resume_optimizer", level="WARNING"),
        ):
            ok, reason, text = optimizer.generate_ats_resume_suggestion("example-value")
        self.assertEqual((ok, text), (False, ""))
        self.assertEqual(reason, f"{optimizer.optimizer_strings('en-US')['bad_request']} (HTTP 400)")
        self.assertNotIn("provider details", reason)
        self.assertEqual(
            post.call_args.args[0],
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent",
        )
        self.assertEqual(post.call_args.kwargs["headers"], {"x-goog-api-key": "example-value"})
        self.assertIs(post.call_args.kwargs["allow_redirects"], False)
        post.return_value.json.assert_not_called()
