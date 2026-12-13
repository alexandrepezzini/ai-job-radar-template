import json
import os
import tempfile
import unittest
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import Mock, patch

import resume_optimizer as optimizer
import weekly_audit as audit


REPO = Path(__file__).resolve().parents[1]
PROFILE_PATH = Path("user_profile.json")


class PendingRoleTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="tmp_rovodev_pending_", dir=REPO)
        self.addCleanup(workspace.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(workspace.name)
        self.enterContext(patch.dict(os.environ, {"GEMINI_API_KEY": "mock-key"}, clear=True))
        self.post = self.enterContext(patch.object(optimizer._gemini_client, "post"))
        self.telegram_post = self.enterContext(patch.object(audit.mv.SESSION, "post"))
        titles = ["Support Engineer", "Développeur Réseau", *[f"Existing Role {i}" for i in range(12)]]
        fixture = {"target_titles": titles, "gemini_opt_in": True}
        PROFILE_PATH.write_bytes(json.dumps(fixture, indent=4).encode() + b"\n")
        self.profile_before = PROFILE_PATH.read_bytes()

    def reply(self, text):
        payload = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": text}]}}]}
        self.post.return_value = Mock(
            status_code=200,
            content=json.dumps(payload).encode("utf-8"),
            **{"json.return_value": payload},
        )
        return audit.analyze_with_gemini("Test weekly report")

    def proposals(self):
        return json.loads(audit.PENDING_ROLES_PATH.read_text(encoding="utf-8"))

    def test_analysis_queues_only_bounded_role_strings_and_preserves_profile(self):
        advice = json.dumps(
            {
                "suggested_roles": [
                    None,
                    42,
                    ["Nested Role"],
                    {"title": "Object Role"},
                    "SUPPORT ENGINEER",
                    "support",
                    "senior/remote engineer",
                    "senior engineer",
                    "Data @ Team",
                    "Cloud <Engineer>",
                    "DEVELOPPEUR RESEAU",
                    " Cloud Engineer ",
                    "CLOUD ENGINEER",
                    "x" * 61,
                    "Short\nRole",
                    "QA",
                    "Release Engineer II 2",
                    "One Two Three Four Five Six Seven",
                    "Ingénieur Réseau",
                    "Platform Engineer",
                    "Fourth Valid Role",
                ],
                "diagnosis": "A sample diagnosis that is never displayed.",
            }
        )

        expected = ["cloud engineer", "ingénieur réseau", "platform engineer"]
        self.assertEqual(self.reply(advice), expected)
        self.assertEqual(self.proposals(), {"suggested_roles": expected})
        self.assertEqual(PROFILE_PATH.read_bytes(), self.profile_before)
        self.post.assert_called_once()
        self.telegram_post.assert_not_called()

    def test_no_proposals_preserve_pending_batch_and_later_batch_replaces_it(self):
        self.reply('{"suggested_roles": ["Platform Engineer"]}')
        before = audit.PENDING_ROLES_PATH.read_bytes()
        self.post.reset_mock()
        with patch.object(audit.os, "replace") as replace:
            with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
                self.assertEqual(audit.analyze_with_gemini("Test weekly report"), [])
            self.post.assert_not_called()
            for advice in (
                "No role suggestions",
                'Commentary\n{"suggested_roles": ["Cloud Engineer"]}',
                '{"suggested_roles": "Not a list"}',
                '{"suggested_roles": [null,]}',
                '{"suggested_roles": [], "suggested_roles": ["Cloud Engineer"]}',
                '{"suggested_roles": []}',
                '{"suggested_roles": ["Support Engineer"]}',
                '{"suggested_roles": ["Cloud Engineer"]}' + " " * audit.MAX_MODEL_TEXT_CHARS,
            ):
                with self.subTest(advice=advice[:80]):
                    self.assertEqual(self.reply(advice), [])
                    self.assertEqual(audit.PENDING_ROLES_PATH.read_bytes(), before)
            replace.assert_not_called()
        self.reply('{"suggested_roles": ["Cloud Engineer"]}')
        self.assertEqual(self.proposals(), {"suggested_roles": ["cloud engineer"]})
        self.assertEqual(PROFILE_PATH.read_bytes(), self.profile_before)

    def test_missing_or_invalid_profile_never_creates_proposal_state(self):
        PROFILE_PATH.unlink()
        advice = '{"suggested_roles": ["Platform Engineer"]}'
        self.assertEqual(self.reply(advice), [])
        self.assertFalse(audit.PENDING_ROLES_PATH.parent.exists())
        self.assertFalse(PROFILE_PATH.exists())
        for profile in (b"{", b"[]", b'{"target_titles": "wrong type"}'):
            with self.subTest(profile=profile):
                PROFILE_PATH.write_bytes(profile)
                self.assertEqual(self.reply(advice), [])
                self.assertFalse(audit.PENDING_ROLES_PATH.parent.exists())
                self.assertEqual(PROFILE_PATH.read_bytes(), profile)

    def test_structured_request_with_header_and_fenced_json_fallback(self):
        self.assertEqual(self.reply('```json\n { "suggested_roles" : [ "Data Engineer" ] }\n```'), ["data engineer"])
        url = self.post.call_args.args[0]
        options = self.post.call_args.kwargs
        self.assertNotIn("?", url)
        self.assertNotIn("mock-key", url)
        self.assertEqual(options["headers"], {"x-goog-api-key": "mock-key"})
        self.assertIs(options["allow_redirects"], False)
        config = options["json"]["generationConfig"]
        self.assertEqual(config["responseMimeType"], "application/json")
        self.assertEqual(config["responseSchema"]["properties"]["suggested_roles"]["maxItems"], 3)

    def test_notification_renders_only_numbered_validated_titles(self):
        profile = json.loads(self.profile_before) | {"language": "pt-BR"}
        PROFILE_PATH.write_text(json.dumps(profile), encoding="utf-8")
        output = json.dumps({
            "diagnosis": "Sample diagnosis with https://example.invalid and @sample",
            "suggested_roles": ["Release & Build Engineer", "Cloud Engineer", "Platform Engineer"],
        })
        model_payload = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": output}]}}]}
        model_response = Mock(
            status_code=200,
            content=json.dumps(model_payload).encode("utf-8"),
            **{"json.return_value": model_payload},
        )
        accepted = Mock(status_code=200, **{"json.return_value": {"ok": True}})
        self.post.return_value = model_response
        self.telegram_post.side_effect = [accepted, accepted]
        with (
            patch.dict(os.environ, {"TELEGRAM_TOKEN": "mock-token", "TELEGRAM_CHAT_ID": "1"}),
            patch.object(audit.cfg, "load_runtime_profile", return_value=profile),
            patch.object(audit.mv, "collect_sources", return_value=([], {})),
            patch.object(audit, "ThreadPoolExecutor") as executor,
        ):
            complete: Future[list[dict]] = Future()
            complete.set_result([])
            executor.return_value.__enter__.return_value.submit.return_value = complete
            audit.run_weekly_audit()
        telegram = self.telegram_post.call_args.kwargs["json"]
        self.assertNotIn("parse_mode", telegram)
        proposal_text = telegram["text"]
        self.assertIn("Sugestões de cargos geradas por IA", proposal_text)
        self.assertIn("1. release & build engineer\n2. cloud engineer\n3. platform engineer", proposal_text)
        self.assertIn("/accept_roles 1 3", proposal_text)
        self.assertIn("/reject_roles", proposal_text)
        report = Path("weekly_audit_report.md").read_text(encoding="utf-8")
        for text in (proposal_text, report):
            self.assertNotIn("example.invalid", text)
            self.assertNotIn("@sample", text)
            self.assertNotIn("Sample diagnosis", text)

    def test_failed_replace_preserves_previous_batch_and_removes_temporary_file(self):
        self.reply('{"suggested_roles": ["Platform Engineer"]}')
        before = audit.PENDING_ROLES_PATH.read_bytes()
        self.post.reset_mock()
        with patch.object(audit.os, "replace", side_effect=OSError("failed write")):
            with self.assertRaises(OSError):
                self.reply('{"suggested_roles": ["Cloud Engineer"]}')
        self.post.assert_called_once()
        self.assertEqual(audit.PENDING_ROLES_PATH.read_bytes(), before)
        self.assertEqual(list(audit.PENDING_ROLES_PATH.parent.iterdir()), [audit.PENDING_ROLES_PATH])
        self.assertEqual(PROFILE_PATH.read_bytes(), self.profile_before)

    def test_analysis_falls_back_to_flash_lite_and_stops_on_invalid_key(self):
        ok_payload = {
            "candidates": [{
                "finishReason": "STOP",
                "content": {"parts": [{"text": '{"suggested_roles": ["Cloud Engineer"]}'}]},
            }],
        }
        overloaded = Mock(status_code=429, content=b"", **{"json.return_value": {}})
        ok = Mock(status_code=200, content=json.dumps(ok_payload).encode("utf-8"), **{"json.return_value": ok_payload})
        self.post.side_effect = [overloaded, ok]
        with self.assertLogs("resume_optimizer", level="WARNING"):
            self.assertEqual(audit.analyze_with_gemini("Test weekly report"), ["cloud engineer"])
        self.assertEqual(
            [call.args[0].rsplit("/", 1)[-1] for call in self.post.call_args_list],
            ["gemini-3.8-flash:generateContent", "gemini-3.5-flash-lite:generateContent"],
        )
        self.post.reset_mock()
        self.post.side_effect = None
        self.post.return_value = Mock(status_code=401, content=b"", **{"json.return_value": {}})
        with self.assertLogs("weekly_audit", level="WARNING"):
            self.assertEqual(audit.analyze_with_gemini("Test weekly report"), [])
        self.post.assert_called_once()
