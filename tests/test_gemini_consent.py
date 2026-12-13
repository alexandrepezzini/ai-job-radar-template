import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import resume_optimizer as optimizer
import setup_wizard
import telegram_commands
import web_setup
import weekly_audit
from test_web_stage1 import HOST, TOKEN, make_handler, read_response

REPO = Path(__file__).resolve().parents[1]
PROFILE = Path("user_profile.json")
RESUME = Path("sanitized_resume.md")
DRAFT = Path("optimized_resume_suggestion.md")
CSV = b"First Name,Last Name,Email Address,Company\nMockFirst,MockLast,mock@example.invalid,Fixture Corp\n"


def multipart(path, *, fields=(), files=()):
    body = b""
    for key, value in fields:
        body += f'--form\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
    for key, filename, data in files:
        body += f'--form\r\nContent-Disposition: form-data; name="{key}"; filename="{filename}"\r\n\r\n'.encode()
        body += data + b"\r\n"
    body += b"--form--\r\n"
    return make_handler(path, [
        ("Host", HOST), ("X-Setup-Token", TOKEN), ("Content-Type", "multipart/form-data; boundary=form"),
        ("Content-Length", str(len(body))),
    ], body)


class GeminiConsentTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="tmp_rovodev_consent_", dir=REPO)
        self.addCleanup(workspace.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(workspace.name)
        self.enterContext(patch.dict(os.environ, {"GEMINI_API_KEY": "mock-key"}, clear=True))
        self.get = self.enterContext(patch.object(optimizer._gemini_client, "get"))
        self.post = self.enterContext(patch.object(optimizer._gemini_client, "post"))
        self.audit_post = self.enterContext(patch.object(weekly_audit.mv.SESSION, "post"))

    def test_key_does_not_enable_optimizer_or_weekly_for_absent_legacy_or_invalid_consent(self):
        for contents in (None, "{", "[]", '{"gemini_enabled":true}', *(
            json.dumps({"gemini_opt_in": flag}) for flag in (False, 1, "true", None)
        )):
            with self.subTest(contents=contents):
                PROFILE.unlink(missing_ok=True)
                if contents:
                    PROFILE.write_text(contents, encoding="utf-8")
                self.assertEqual(optimizer.generate_ats_resume_suggestion()[1], optimizer.GEMINI_DISABLED)
                self.assertEqual(weekly_audit.analyze_with_gemini("Test report"), [])
        self.get.assert_not_called()
        self.post.assert_not_called()
        self.audit_post.assert_not_called()

    def test_telegram_optimizer_cannot_bypass_persisted_consent(self):
        PROFILE.write_text('{"gemini_enabled":true}', encoding="utf-8")
        with patch.object(telegram_commands, "reserve_rate_limit", return_value=True):
            changed, reply, _ = telegram_commands.handle_command_text("/optimize_resume", {})
        self.assertFalse(changed)
        self.assertEqual(reply, telegram_commands.STRINGS["en-US"]["chat_resume_failed"])
        self.get.assert_not_called()
        self.post.assert_not_called()

    def _mock_optimizer_draft(self, resume_text):
        self.post.return_value.status_code = 200
        self.post.return_value.content = b"{}"
        self.post.return_value.json.return_value = {"candidates": [{
            "finishReason": "STOP",
            "content": {"parts": [{"text": json.dumps({
                "resume": resume_text, "keywords": "Terraform", "tips": "Study Kubernetes",
            })}]},
        }]}

    def test_explicit_saved_opt_in_uses_60k_budget_for_optimizer_and_audit(self):
        PROFILE.write_text('{"gemini_opt_in":true}', encoding="utf-8")
        RESUME.write_text("x" * 59_970 + " GROWTH-LATE-MARKER " + "x" * 10 + " TAIL-MARKER", encoding="utf-8")
        self._mock_optimizer_draft("Draft")
        self.assertTrue(optimizer.generate_ats_resume_suggestion()[0])
        self.assertTrue(DRAFT.is_file())
        optimizer_prompt = self.post.call_args.kwargs["json"]["contents"][0]["parts"][0]["text"]
        self.post.return_value.json.return_value = {
            "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"suggested_roles": []}'}]}}]
        }
        weekly_audit.analyze_with_gemini("Test report")
        audit_prompt = self.post.call_args.kwargs["json"]["contents"][0]["parts"][0]["text"]
        self.audit_post.assert_not_called()
        for prompt in (optimizer_prompt, audit_prompt):
            self.assertIn("GROWTH-LATE-MARKER", prompt)
            self.assertNotIn("TAIL-MARKER", prompt)

    def test_in_memory_optimizer_requires_its_own_strict_consent(self):
        PROFILE.write_text('{"gemini_opt_in":true}', encoding="utf-8")
        for flag in (False, 1, "true"):
            # Simulate loosely typed input crossing the runtime consent boundary.
            result = optimizer.generate_ats_resume_suggestion(
                profile_text="Fixture", gemini_opt_in=flag,  # type: ignore[arg-type]
            )
            self.assertEqual(result[1], optimizer.GEMINI_DISABLED)
        self.get.assert_not_called()
        self.post.assert_not_called()

    def test_preview_requires_opt_in_and_apply_is_the_only_preview_write(self):
        RESUME.write_text("Existing fixture", encoding="utf-8")
        PROFILE.write_text('{"gemini_opt_in":true}', encoding="utf-8")
        DRAFT.write_text("Existing draft", encoding="utf-8")
        fields = (("gemini_key", "mock-key"),)
        files = (("cv_file", "resume.txt", b"support engineering"),
                 ("growth_file", "growth.txt", b"x" * 14000 + b" late achievement"))
        for consent in ((), (("gemini_opt_in", "true"),), (("gemini_opt_in", "1"),) * 2):
            preview = multipart("/optimize-resume-only", fields=fields + consent, files=files)
            preview.do_POST()
            self.assertEqual(read_response(preview)[0], 400)
        self.get.assert_not_called()
        self.post.assert_not_called()
        self._mock_optimizer_draft("Updated fixture. Improved throughput by 83%.")
        preview = multipart("/optimize-resume-only", fields=fields + (("gemini_opt_in", "1"),), files=files)
        preview.do_POST()
        self.assertEqual(read_response(preview)[0], 200)
        self.assertIn("late achievement", self.post.call_args.kwargs["json"]["contents"][0]["parts"][0]["text"])
        self.assertEqual(RESUME.read_text(encoding="utf-8"), "Existing fixture")
        self.assertEqual(PROFILE.read_text(encoding="utf-8"), '{"gemini_opt_in":true}')
        self.assertEqual(DRAFT.read_text(encoding="utf-8"), "Existing draft")
        apply = multipart("/apply-optimized-resume")
        apply.server = preview.server
        apply.do_POST()
        self.assertEqual(read_response(apply)[0], 200)
        self.assertEqual(RESUME.read_text(encoding="utf-8"), "Updated fixture. Improved throughput by 83%.\n")
        self.assertIn("⚠ Numbers to verify: 83%", json.loads(read_response(preview)[2])["content"])
        self.assertEqual(PROFILE.read_text(encoding="utf-8"), '{"gemini_opt_in":true}')
        self.assertEqual(apply.server.optimized_preview, "")

    def test_apply_rejects_unstructured_preview_in_saved_locale(self):
        PROFILE.write_text('{"language":"pt-BR"}', encoding="utf-8")
        RESUME.write_text("Existing fixture", encoding="utf-8")
        apply = multipart("/apply-optimized-resume")
        apply.server.optimized_preview = "Old unstructured preview containing recommendations"
        apply.do_POST()
        status, _, reply = read_response(apply)
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(reply)["error"], optimizer.optimizer_strings("pt-BR")["invalid_preview"])
        self.assertEqual(RESUME.read_text(encoding="utf-8"), "Existing fixture")

    def test_telegram_generates_draft_without_changing_active_resume(self):
        saved = '{"gemini_opt_in":true,"language":"es-MX"}'
        PROFILE.write_text(saved, encoding="utf-8")
        RESUME.write_text("Existing fixture", encoding="utf-8")
        self._mock_optimizer_draft("Replacement fixture.")
        with patch.object(telegram_commands, "reserve_rate_limit", return_value=True):
            changed, reply, _ = telegram_commands.handle_command_text("/optimize_resume", json.loads(saved))
        self.assertFalse(changed)
        self.assertEqual(reply, telegram_commands.STRINGS["es-MX"]["chat_resume_generated"])
        self.assertEqual(RESUME.read_text(encoding="utf-8"), "Existing fixture")
        self.assertEqual(PROFILE.read_text(encoding="utf-8"), saved)
        self.assertIn("Replacement fixture.", DRAFT.read_text(encoding="utf-8"))

    def test_csv_and_resume_preview_are_write_free_save_persists_only_sanitized_values(self):
        files = (("cv_file", "resume.txt", b"support engineering: contact mock@example.invalid"),
                 ("connections_file", "Connections.csv", CSV))
        preview = multipart("/preview-roles", files=files)
        preview.do_POST()
        self.assertEqual(read_response(preview)[0], 200)
        self.assertEqual(list(Path.cwd().iterdir()), [])
        PROFILE.write_text('{"gemini_opt_in":true}', encoding="utf-8")
        save = multipart("/", fields=(("gemini_key", "mock-key"), ("github_pat", "mock-pat"),
                                      ("optimize_resume", "1"), ("run_now", "1")), files=files)
        with (
            patch.object(web_setup, "test_telegram"),
            patch.object(web_setup, "verify_private_repo_guard", return_value=True),
            patch.object(web_setup, "push_secrets_and_trigger", return_value={}) as push,
            patch.object(web_setup, "toggle_audit_schedule") as schedule,
            patch.object(web_setup, "provisioning_messages", return_value=[]),
        ):
            save.do_POST()
        self.assertEqual(read_response(save)[0], 200)
        self.assertEqual(set(Path.cwd().iterdir()), {Path.cwd() / PROFILE, Path.cwd() / RESUME})
        raw = PROFILE.read_text(encoding="utf-8")
        self.assertIs(json.loads(raw)["gemini_opt_in"], False)
        self.assertEqual(json.loads(raw)["network_connections"], {"Fixture Corp": 1})
        self.assertNotIn("MockFirst", raw)
        self.assertNotIn("mock@example.invalid", raw + RESUME.read_text(encoding="utf-8"))
        self.assertNotIn("mock-key", push.call_args.args[0].values())
        self.assertEqual(push.call_args.args[1], [])
        schedule.assert_called_once_with(False)
        self.get.assert_not_called()
        self.post.assert_not_called()

    def test_web_save_with_opt_in_passes_in_memory_profile_to_optimizer(self):
        fields = (("gemini_opt_in", "1"), ("gemini_key", "mock-key"), ("optimize_resume", "1"))
        files = (("cv_file", "resume.txt", b"support engineering"),)
        handler = multipart("/", fields=fields, files=files)
        with (
            patch.object(web_setup, "test_telegram"),
            patch.object(
                web_setup, "generate_ats_resume_suggestion", return_value=(True, "Draft ready", "Draft"),
            ) as gen,
            patch.object(web_setup, "toggle_audit_schedule") as schedule,
        ):
            handler.do_POST()
        self.assertEqual(read_response(handler)[0], 200)
        self.assertIs(json.loads(PROFILE.read_text(encoding="utf-8"))["gemini_opt_in"], True)
        gen.assert_called_once_with("mock-key", profile_text=RESUME.read_text(encoding="utf-8").rstrip("\n"),
                                    gemini_opt_in=True, locale="en-US")
        schedule.assert_called_once_with(True)

    def test_cli_writes_consent_from_answer_even_without_a_key(self):
        for answer, expected in (("", False), ("y", True)):
            with self.subTest(answer=answer), ExitStack() as stack:
                answers = ["1", "", "", "", "", "", "", "", "1", "1", answer]
                stack.enter_context(patch("builtins.input", side_effect=answers))
                stack.enter_context(patch("builtins.print"))
                secret = stack.enter_context(patch.object(setup_wizard, "_read_secret", return_value=""))
                stack.enter_context(patch.object(setup_wizard, "test_telegram", return_value=True))
                schedule = stack.enter_context(patch.object(setup_wizard, "toggle_audit_schedule"))
                setup_wizard.run_wizard()
                self.assertIs(json.loads(PROFILE.read_text(encoding="utf-8"))["gemini_opt_in"], expected)
                self.assertEqual(secret.call_count, 3 if expected else 2)
                schedule.assert_called_once_with(expected)
