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


def command(update_id, text, *, chat_id=123, sender_id=123, chat_type="private", **extra):
    message = {"chat": {"id": chat_id, "type": chat_type}, "from": {"id": sender_id}, "text": text, **extra}
    return {"update_id": update_id, "message": message}


class TestChatOpsStage1(unittest.TestCase):
    def setUp(self):
        repo_root = Path(__file__).resolve().parents[1]
        scratch = self.enterContext(tempfile.TemporaryDirectory(prefix="tmp_rovodev_chatops_", dir=repo_root))
        self.enterContext(chdir(scratch))
        self.enterContext(patch.dict(os.environ, {"TELEGRAM_TOKEN": "fake", "TELEGRAM_CHAT_ID": "123"}))
        self.enterContext(patch.object(chatops, "enforce_private_actions_guard"))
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

    def test_later_ack_failure_preserves_earlier_acknowledged_writes_for_persistence(self):
        self.get.side_effect = [updates(command(41, "/age 15"), command(42, "/age 25")), updates(),
                                response({"ok": False})]
        with self.assertRaisesRegex(RuntimeError, "Telegram getUpdates did not succeed"):
            chatops.process_commands()
        self.assertEqual(json.loads(self.profile.read_text())["max_job_age_days"], 15)
        self.assertEqual(len(json.loads(chatops.LIMITS_PATH.read_text())["hourly"]), 1)
        self.post.assert_called_once()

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
        self.get.side_effect = [updates(command(41, "/timezone UTC+5:30"), command(42, "/frequencia 2x")),
                                updates(), updates()]

        snapshots = []

        def reply(_url, **_kwargs):
            snapshots.append(json.loads(self.profile.read_text(encoding="utf-8")))
            return response({"ok": True})

        self.post.side_effect = reply
        chatops.process_commands()
        saved = json.loads(self.profile.read_text(encoding="utf-8"))
        self.assertEqual(snapshots, [{"language": "pt-BR", "utc_offset": 5.5, "frequency": "1x"}, saved])
        self.assertEqual(saved["utc_offset"], 5.5)
        self.assertEqual(saved["schedule"], "2x")
        self.assertEqual(saved["frequency"], "2x")
        self.assertEqual(workflow.read_bytes(), original)
        self.assertEqual(list(Path(".github").rglob("*.yml")), [workflow])
        self.assertIn("UTC+5:30", self.post.call_args_list[0].kwargs["json"]["text"])
        self.assertIn("Preferência de frequência salva", self.reply_text())
        self.assertIn("- cron: '17 12,22 * * *'", self.reply_text())
        self.assertIn("Horário UTC: 12:17, 22:17", self.reply_text())
        self.assertIn("Horário local (UTC+5:30): 17:47, 03:47", self.reply_text())

    def test_weekly_cron_local_time_can_roll_into_tuesday(self):
        _, reply, _ = chatops.handle_command_text("/schedule weekly", {"language": "es-MX", "utc_offset": 14})
        self.assertIn("- cron: '17 12 * * 1'", reply)
        self.assertIn("Hora UTC: lunes a las 12:17", reply)
        self.assertIn("Hora local (UTC+14): martes a las 02:17", reply)

    def test_timezone_accepts_fixed_offset_formats(self):
        for value, expected, label in (("5.5", 5.5, "UTC+5:30"), ("-03:30", -3.5, "UTC-3:30"),
                                       ("utc+5:45", 5.75, "UTC+5:45"), ("-12", -12, "UTC-12"),
                                       ("+14", 14, "UTC+14")):
            with self.subTest(value=value):
                prof: dict[str, object] = {}
                changed, reply, _ = chatops.handle_command_text(f"/timezone {value}", prof)
                self.assertTrue(changed)
                self.assertEqual(prof["utc_offset"], expected)
                self.assertEqual(reply, f"UTC offset updated: {label}")

    def test_schedule_uses_existing_offset_or_safe_default(self):
        for offset, label, time in ((5.5, "UTC+5:30", "17:47"), (-3.5, "UTC-3:30", "08:47"),
                                    (False, "UTC-3", "09:17"), ("NaN", "UTC-3", "09:17")):
            with self.subTest(offset=offset):
                _, reply, _ = chatops.handle_command_text("/schedule 1x", {"utc_offset": offset})
                self.assertIn("UTC time: 12:17", reply)
                self.assertIn(f"Local time ({label}): {time}", reply)

    def test_invalid_timezone_args_do_not_change_profile_or_reserve_quota(self):
        prof = {"language": "pt-BR", "utc_offset": 5.5}
        reserve = Mock()
        for value in ("UTC+05:60", "14.25", "-12.5", "NaN", "inf", "5_0e-1", "５.５", "UTC+5:30\n"):
            with self.subTest(value=value):
                changed, reply, action = chatops.handle_command_text(f"/timezone {value}", prof, reserve=reserve)
                self.assertFalse(changed)
                self.assertEqual(action, "")
                self.assertTrue(reply.startswith("Formato esperado: /timezone"))
                self.assertIn("UTC+5:30", reply)
                self.assertEqual(prof["utc_offset"], 5.5)
        reserve.assert_not_called()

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
        first, second = [call.kwargs["json"]["text"] for call in self.post.call_args_list]
        self.assertIn("https://github.com/alexandrepezzini/ai-job-radar-template/releases", first)
        self.assertIn("desativadas", first)
        self.assertEqual(second, STRINGS["pt-BR"]["chat_daily_limit"])
        self.assertEqual(self.profile.read_bytes(), original)
        self.assertEqual({*Path().iterdir()}, {self.profile, Path("state")})
        self.assertEqual({*Path("state").iterdir()}, {chatops.LIMITS_PATH})

    def test_safe_reply_failure_does_not_block_later_command(self):
        self.get.side_effect = [updates(command(42, "/status"), command(43, "/status")), updates(), updates()]
        self.post.side_effect = [requests.Timeout("private token-bearing URL"), response({"ok": True})]
        with self.assertLogs() as logs:
            chatops.process_commands()
        self.assertEqual(self.post.call_count, 2)
        self.assertNotIn("private token-bearing URL", " ".join(logs.output))

    def poll(self, *batch):
        self.get.side_effect = [updates(*batch), *(updates() for _ in batch)]
        chatops.process_commands()

    def make_pending(self, roles):
        chatops.PENDING_ROLES_PATH.parent.mkdir(exist_ok=True)
        chatops.PENDING_ROLES_PATH.write_text(json.dumps({"suggested_roles": roles}), encoding="utf-8")
        return chatops.PENDING_ROLES_PATH

    def test_only_exact_private_sender_and_message_is_handled(self):
        self.poll(
            command(1, "/optimize_resume@RadarBot", chat_type="group"),
            command(2, "/optimize_resume@RadarBot", sender_id=124),
            command(3, "/optimize_resume@RadarBot", chat_id=124),
            command(4, "/optimize_resume@RadarBot", sender_id="123"),
            command(5, "/optimize_resume@RadarBot", **{"from": None}),
            command(6, "/optimize_resume@RadarBot", forward_origin={}),
            command(7, "/optimize_resume@RadarBot", forward_date=0),
            command(8, "/optimize_resume@RadarBot", sender_chat=None),
            {"update_id": 9, "edited_message": command(9, "/optimize_resume@RadarBot")["message"]},
            command(10, "/status"),
        )
        self.post.assert_called_once()
        self.assertIn("Configurações:", self.reply_text())
        self.assertTrue(all(call.args[0].endswith("/getUpdates") for call in self.get.call_args_list))
        self.assertFalse(chatops.LIMITS_PATH.exists())

    def test_get_me_once_only_exact_case_insensitive_bot_suffix_is_handled(self):
        self.get.side_effect = [
            updates(command(1, "/timezone@OtherBot +14"), command(2, "/timezone@radarbot +8"),
                    command(3, "/STATUS@RadarBot")),
            updates(), response({"ok": True, "result": {"is_bot": True, "username": "RadarBot"}}),
            updates(), updates(),
        ]
        chatops.process_commands()
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual(sum(call.args[0].endswith("/getMe") for call in self.get.call_args_list), 1)
        self.assertEqual(json.loads(self.profile.read_text(encoding="utf-8"))["utc_offset"], 8)
        self.assertIn("UTC: 8", self.reply_text())

    def test_bad_bot_identity_fails_closed_without_blocking_plain_command(self):
        self.get.side_effect = [
            updates(command(1, "/audit@RadarBot"), command(2, "/search@RadarBot"), command(3, "/status")),
            updates(), response({"ok": False, "result": {"username": "RadarBot"}}), updates(), updates(),
        ]
        with patch.object(chatops, "trigger_gh_wf") as dispatch, self.assertLogs():
            chatops.process_commands()
        dispatch.assert_not_called()
        self.post.assert_called_once()

    def test_invalid_args_are_localized_without_echoing_input_or_charging_quota(self):
        invalid = ["/preset nope", "/hours 25-3", "/hours\n2-3", "/timezone +15", "/fit 99", "/age 0",
                   "/salary_brl 12,00", "/salary_brl 1,000.000", "/salary_usd ４０００", "/region Name\u200b",
                   "/roles CEO,", "/status extra", "/schedule", "/reject_roles 1"]
        self.poll(*(command(i, text) for i, text in enumerate(invalid, 1)))
        self.assertEqual(self.post.call_count, len(invalid))
        for call, text in zip(self.post.call_args_list, invalid, strict=True):
            reply = call.kwargs["json"]["text"]
            self.assertTrue(reply.startswith("Formato esperado: " + text.split()[0]))
            self.assertNotIn("nope", reply)
        self.assertFalse(chatops.LIMITS_PATH.exists())

    def test_salary_accepts_only_consistent_integer_grouping(self):
        for value in ("4000", "4,000", "4.000"):
            with self.subTest(value=value):
                prof = {"language": "es-MX"}
                changed, reply, _ = chatops.handle_command_text(f"/salary_usd {value}", prof)
                self.assertTrue(changed)
                self.assertEqual(prof["min_salary_usd"], 4000)
                self.assertEqual(reply, "Configuración guardada (Salario mínimo (USD)): 4000")

    def test_hourly_limit_is_shared_persistent_and_expires(self):
        with patch.object(chatops.time, "time", return_value=100_000) as clock:
            self.poll(*(command(i, f"/age {i}") for i in range(1, 11)))
            self.poll(command(11, "/senior off"))
            self.assertEqual(self.reply_text(), STRINGS["pt-BR"]["chat_hourly_limit"])
            self.assertEqual(json.loads(chatops.LIMITS_PATH.read_text())["hourly"], [100_000] * 10)
            self.poll(command(12, "/status"))
            self.assertIn("Configurações:", self.reply_text())
            clock.return_value += 3600
            self.poll(command(13, "/senior off"))
            self.assertIs(json.loads(self.profile.read_text())["senior_only"], False)
            self.assertEqual(json.loads(chatops.LIMITS_PATH.read_text())["hourly"], [103_600])

    def test_daily_limits_are_independent_and_survive_handler_and_reply_errors(self):
        with (
            patch.object(chatops.time, "time", return_value=100_000) as clock,
            patch("resume_optimizer.generate_ats_resume_suggestion", side_effect=RuntimeError("private detail"))
            as optimize,
            self.assertLogs(),
        ):
            self.post.side_effect = [requests.Timeout("private detail"), *(response({"ok": True}) for _ in range(4))]
            self.poll(command(1, "/optimize_resume"))
            self.poll(command(2, "/otimizar_curriculo"))
            self.assertEqual(self.reply_text(), STRINGS["pt-BR"]["chat_daily_limit"])
            self.poll(command(3, "/update"))
            self.assertIn("desativadas", self.reply_text())
            clock.return_value += 86400
            self.poll(command(4, "/optimize_resume"))
            self.assertEqual(optimize.call_count, 2)

    def test_invalid_limits_or_write_failure_do_not_trigger_side_effects(self):
        chatops.LIMITS_PATH.parent.mkdir()
        chatops.LIMITS_PATH.write_text('{"hourly": [true]}', encoding="utf-8")
        with patch.object(chatops, "trigger_gh_wf") as dispatch, self.assertLogs():
            self.poll(command(1, "/search"))
            dispatch.assert_not_called()
            self.assertEqual(self.reply_text(), STRINGS["pt-BR"]["chat_command_failed"])
            chatops.LIMITS_PATH.unlink()
            with patch.object(chatops, "write_json", side_effect=OSError("private file detail")):
                self.poll(command(2, "/audit"))
            dispatch.assert_not_called()
        self.assertEqual(self.reply_text(), STRINGS["pt-BR"]["chat_command_failed"])

    def test_accept_roles_only_adds_selected_titles_then_clears_batch(self):
        titles = [f"Original Title {i}" for i in range(14)]
        self.profile.write_text(json.dumps({"target_titles": titles, "language": "es-MX"}), encoding="utf-8")
        pending = self.make_pending(["Cloud Security", "Technical Account Manager", "Développeur Logiciel"])
        writes = []
        write = chatops.write_json

        def tracked(path, data):
            writes.append(path)
            write(path, data)

        with patch.object(chatops, "write_json", side_effect=tracked):
            self.poll(command(1, "/accept_roles 3 1"))
        self.assertEqual(json.loads(self.profile.read_text())["target_titles"],
                         [*titles, "cloud security", "développeur logiciel"])
        self.assertEqual(json.loads(pending.read_text()), {"suggested_roles": []})
        self.assertEqual(writes, [chatops.LIMITS_PATH, self.profile, pending])
        self.assertIn("Se conservaron todos los puestos anteriores", self.reply_text())
        self.poll(command(2, "/accept_roles 3 1"))
        self.assertEqual(self.reply_text(), STRINGS["es-MX"]["chat_no_pending_roles"])

    def test_reject_roles_clears_without_writing_profile(self):
        original = self.profile.read_bytes()
        pending = self.make_pending(["Cloud Security"])
        self.poll(command(1, "/reject_roles"))
        self.assertEqual(json.loads(pending.read_text()), {"suggested_roles": []})
        self.assertEqual(self.profile.read_bytes(), original)
        self.assertEqual(self.reply_text(), STRINGS["pt-BR"]["chat_roles_rejected"])

    def test_invalid_proposal_and_duplicate_selection_do_not_write_state(self):
        self.profile.write_text(json.dumps({"target_titles": ["Cloud Sécúrity"], "language": "pt-BR"}),
                                encoding="utf-8")
        original = self.profile.read_bytes()
        pending = self.make_pending(["Technical Account Manager", "support", "CLOUD SECURITY"])
        proposals = pending.read_bytes()
        self.poll(command(1, "/accept_roles 1 1"), command(2, "/accept_roles 1 2"),
                  command(3, "/accept_roles 3"), command(4, "/reject_roles", sender_id=124))
        self.assertEqual(self.post.call_count, 3)
        self.assertEqual(self.reply_text(), STRINGS["pt-BR"]["chat_invalid_proposal"])
        self.assertEqual(pending.read_bytes(), proposals)
        self.assertEqual(self.profile.read_bytes(), original)
        self.assertFalse(chatops.LIMITS_PATH.exists())

    def test_malformed_pending_schema_fails_without_writing_profile_or_quota(self):
        pending = self.make_pending({"1": "Cloud Security"})
        proposals, original = pending.read_bytes(), self.profile.read_bytes()
        with self.assertLogs():
            self.poll(command(1, "/accept_roles 1"), command(2, "/reject_roles"))
        self.assertEqual(self.reply_text(), STRINGS["pt-BR"]["chat_command_failed"])
        self.assertEqual(pending.read_bytes(), proposals)
        self.assertEqual(self.profile.read_bytes(), original)
        self.assertFalse(chatops.LIMITS_PATH.exists())

    def test_failed_profile_write_preserves_pending_batch_and_original_profile(self):
        pending = self.make_pending(["Cloud Security"])
        proposals, original = pending.read_bytes(), self.profile.read_bytes()
        replace = chatops.os.replace

        def fail_profile_write(source, target):
            if target == self.profile:
                raise OSError("private detail")
            replace(source, target)

        with patch.object(chatops.os, "replace", side_effect=fail_profile_write), self.assertLogs() as logs:
            self.poll(command(1, "/accept_roles 1"))
        self.assertNotIn("private detail", " ".join(logs.output))
        self.assertEqual(self.reply_text(), STRINGS["pt-BR"]["chat_command_failed"])
        self.assertEqual(self.profile.read_bytes(), original)
        self.assertEqual(pending.read_bytes(), proposals)
        self.assertEqual({*Path().iterdir()}, {self.profile, Path("state")})
