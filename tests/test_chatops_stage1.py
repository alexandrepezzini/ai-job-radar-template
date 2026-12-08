import json
import os
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import Mock, patch

import requests

import telegram_commands as chatops
from i18n import STRINGS


def response(data=None, *, status=200, json_error=None):
    reply = Mock(status_code=status)
    reply.json.return_value = data
    reply.json.side_effect = json_error
    return reply


def updates(*batch):
    return response({"ok": True, "result": list(batch)})


def command(update_id, text):
    return {"update_id": update_id, "message": {"chat": {"id": 123}, "text": text}}


class TestChatOpsStage1(unittest.TestCase):
    def setUp(self):
        repo_root = Path(__file__).resolve().parents[1]
        scratch = self.enterContext(tempfile.TemporaryDirectory(prefix="tmp_rovodev_chatops_", dir=repo_root))
        self.enterContext(chdir(scratch))
        self.enterContext(patch.dict(os.environ, {"TELEGRAM_TOKEN": "fake", "TELEGRAM_CHAT_ID": "123"}))
        self.get = self.enterContext(patch.object(chatops.requests, "get"))
        self.post = self.enterContext(patch.object(chatops.requests, "post", return_value=response({"ok": True})))
        self.profile = Path("user_profile.json")
        self.profile.write_text(
            json.dumps({"language": "pt-BR", "utc_offset": -3, "frequency": "1x"}), encoding="utf-8"
        )

    def reply_text(self):
        return self.post.call_args.kwargs["json"]["text"]

    def test_ack_succeeds_before_optimizer_crashes_and_fallback_omits_error_details(self):
        sequence = []

        def get(_url, *, params, **_kwargs):
            sequence.append(params.get("offset"))
            return updates() if "offset" in params else updates(command(42, "/optimize_resume"))

        def optimize():
            sequence.append("optimize")
            raise RuntimeError("private error details")

        self.get.side_effect = get
        with patch("resume_optimizer.generate_ats_resume_suggestion", side_effect=optimize), self.assertLogs() as logs:
            chatops.process_commands()
        self.assertEqual(sequence, [None, 43, "optimize"])
        self.assertEqual(self.get.call_args.kwargs["params"], {"offset": 43, "limit": 1, "timeout": 0})
        self.assertEqual(self.reply_text(), STRINGS["pt-BR"]["chat_command_failed"])
        self.assertNotIn("private error details", " ".join(logs.output))
        self.assertFalse(Path("seen_jobs.json").exists())

    def test_failed_ack_stops_batch_without_handling_or_skipping_forward(self):
        failure_cases = (
            response({"ok": True, "result": []}, status=401),
            response({"ok": False, "result": []}),
            response({"ok": 1, "result": []}),
            response({"ok": True, "result": {}}),
            response(json_error=ValueError("invalid JSON")),
            requests.Timeout("private transport details"),
        )
        for failure in failure_cases:
            with self.subTest(failure=failure):
                self.get.reset_mock()
                self.get.side_effect = [updates(command(44, "/status"), command(42, "/optimize_resume")), failure]
                with patch.object(chatops, "handle_command_text") as handler:
                    with self.assertRaisesRegex(RuntimeError, "Telegram getUpdates did not succeed"):
                        chatops.process_commands()
                    handler.assert_not_called()
                self.assertEqual(self.get.call_count, 2)
                self.assertEqual(self.get.call_args.kwargs["params"]["offset"], 43)
                self.post.assert_not_called()

    def test_legacy_offset_read_only_and_invalid_or_duplicate_ids_ignored(self):
        seen = Path("seen_jobs.json")
        original = b'{"_tg_offset": 41, "seen_job": true}\n'
        seen.write_bytes(original)
        self.get.side_effect = [
            updates(command(41, "/status"), command(True, "/status"), command(42, "/status"), command(42, "/status")),
            updates(),
        ]
        chatops.process_commands()
        self.assertEqual([call.kwargs["params"]["offset"] for call in self.get.call_args_list], [42, 43])
        self.post.assert_called_once()
        self.assertEqual(seen.read_bytes(), original)

    def test_schedule_persists_before_localized_reply_without_workflow_edit(self):
        workflow = Path(".github/workflows/job_monitor.yml")
        workflow.parent.mkdir(parents=True)
        original = b"on:\n  schedule:\n    - cron: '17 12 * * *'\n"
        workflow.write_bytes(original)
        self.get.side_effect = [updates(command(42, "/frequencia 2x")), updates()]

        snapshots = []

        def reply(_url, **_kwargs):
            snapshots.append(json.loads(self.profile.read_text(encoding="utf-8")))
            return response({"ok": True})

        self.post.side_effect = reply
        chatops.process_commands()
        saved = json.loads(self.profile.read_text(encoding="utf-8"))
        self.assertEqual(snapshots, [saved])
        self.assertEqual(saved["schedule"], "2x")
        self.assertEqual(saved["frequency"], "2x")
        self.assertEqual(workflow.read_bytes(), original)
        self.assertEqual(list(Path(".github").rglob("*.yml")), [workflow])
        self.assertIn("Preferência de frequência salva", self.reply_text())
        self.assertIn("- cron: '17 12,22 * * *'", self.reply_text())
        self.assertIn("09:17, 19:17", self.reply_text())

    def test_weekly_cron_local_time_can_roll_into_tuesday(self):
        _, reply, _ = chatops.handle_command_text("/schedule weekly", {"language": "es-MX", "utc_offset": 14})
        self.assertIn("- cron: '17 12 * * 1'", reply)
        self.assertIn("martes a las 02:17", reply)

    def test_optimizer_return_contract_does_not_send_draft_or_mark_profile_changed(self):
        for ok, key in [(True, "chat_resume_generated"), (False, "chat_resume_failed")]:
            with (
                self.subTest(ok=ok),
                patch(
                    "resume_optimizer.generate_ats_resume_suggestion",
                    return_value=(ok, "private API detail", "draft body"),
                ),
            ):
                self.assertEqual(
                    chatops.handle_command_text("/optimize_resume", {}), (False, STRINGS["en-US"][key], "")
                )

    def test_update_aliases_only_reply_with_official_release_guidance(self):
        original = self.profile.read_bytes()
        self.get.side_effect = [updates(command(42, "/update"), command(43, "/atualizar")), updates(), updates()]
        with patch("subprocess.Popen") as spawn:
            chatops.process_commands()
        spawn.assert_not_called()
        self.assertEqual(self.get.call_count, 3)
        self.assertTrue(all(call.args[0].endswith("/getUpdates") for call in self.get.call_args_list))
        self.assertEqual(self.post.call_count, 2)
        for call in self.post.call_args_list:
            self.assertTrue(call.args[0].endswith("/sendMessage"))
            self.assertIn(
                "https://github.com/alexandrepezzini/ai-job-radar-template/releases", call.kwargs["json"]["text"]
            )
            self.assertIn("desativadas", call.kwargs["json"]["text"])
        self.assertEqual(self.profile.read_bytes(), original)
        self.assertEqual(list(Path().iterdir()), [self.profile])

    def test_safe_reply_failure_does_not_block_later_command(self):
        self.get.side_effect = [updates(command(42, "/status"), command(43, "/status")), updates(), updates()]
        self.post.side_effect = [requests.Timeout("private token-bearing URL"), response({"ok": True})]
        with self.assertLogs() as logs:
            chatops.process_commands()
        self.assertEqual(self.post.call_count, 2)
        self.assertNotIn("private token-bearing URL", " ".join(logs.output))
