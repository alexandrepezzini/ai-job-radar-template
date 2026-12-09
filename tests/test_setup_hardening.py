import base64
import io
import os
import shutil
import subprocess
import unittest
from contextlib import ExitStack
from unittest.mock import Mock, mock_open, patch

import requests
from pypdf import PdfWriter

import core_setup
import setup_wizard
import web_setup
from test_web_stage1 import HOST, TOKEN, make_handler, read_response

REPO = "example-org/private.radar"
PAT = "github_pat_mock_fixture"  # noqa: S105
API = f"https://api.github.com/repos/{REPO}"
WORKFLOW = "job_monitor.yml"
SECRETS = {"TELEGRAM_TOKEN": "mock value one", "TELEGRAM_CHAT_ID": "mock value two"}


def response(status, data=None):
    return Mock(status_code=status, **{"json.return_value": data})


class ProvisioningTests(unittest.TestCase):
    def setUp(self) -> None:
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.git_executable = os.path.abspath("git-fixture")
        stack.enter_context(patch.object(shutil, "which", return_value=self.git_executable))
        self.git = stack.enter_context(
            patch.object(core_setup.subprocess, "check_output", return_value=f"git@github.com:{REPO}.git\n".encode())
        )
        self.metadata = {"full_name": REPO.upper(), "private": True, "visibility": "private",
                         "default_branch": "release/radar"}
        self.private = response(200, self.metadata)
        self.public_key = response(200, {"key_id": "fixture", "key": base64.b64encode(bytes(32)).decode()})
        self.get = stack.enter_context(
            patch.object(requests.Session, "get", side_effect=[self.private, self.public_key])
        )
        self.put = stack.enter_context(patch.object(requests.Session, "put"))
        self.post = stack.enter_context(patch.object(requests.Session, "post"))
        self.encrypt = stack.enter_context(patch.object(core_setup.public, "SealedBox"))
        self.encrypt.return_value.encrypt.return_value = b"encrypted-fixture"

    def provision(self, token=PAT):
        return core_setup.push_secrets_and_trigger(SECRETS, [WORKFLOW], token=token)

    def test_provisioning_session_disables_ambient_credentials(self):
        with core_setup._provisioning_session() as session:
            self.assertFalse(session.trust_env)

    def test_explicit_token_is_required_and_no_git_credentials_are_read(self):
        for blank in ("", "classic-or-malformed"):
            self.assertFalse(self.provision(blank)["secrets_saved"])
        self.get.assert_not_called()
        self.git.assert_not_called()
        self.put.assert_not_called()
        self.post.assert_not_called()
        self.assertEqual(core_setup.get_github_repo(), REPO)
        self.git.assert_called_once_with(
            [self.git_executable, "remote", "get-url", "origin"], stderr=subprocess.DEVNULL, timeout=5
        )

    def test_unverified_origin_never_reaches_secret_or_dispatch_endpoint(self):
        for result in (response(200, {"private": False}), response(404), response(302), requests.Timeout()):
            with self.subTest(result=result):
                self.get.reset_mock()
                self.get.side_effect = [result]
                self.assertEqual(set(self.provision()["failed_secrets"]), set(SECRETS))
                self.get.assert_called_once()
                self.assertEqual(self.get.call_args.args, (API,))
        self.put.assert_not_called()
        self.post.assert_not_called()

    def test_invalid_branch_reports_failed_dispatch_but_preserves_secret_result(self):
        for branch in (None, 42, "", " main", "main\n", "bad..branch", "bad//branch", "refs/heads/main", "HEAD"):
            with self.subTest(branch=branch):
                self.get.side_effect = [response(200, {**self.metadata, "default_branch": branch}), self.public_key]
                self.put.return_value = response(201)
                result = self.provision()
                self.assertTrue(result["secrets_saved"])
                self.assertEqual(result["triggered"], [])
                self.assertEqual(result["failed_workflows"], [WORKFLOW])
        self.post.assert_not_called()

    def test_secrets_only_does_not_require_a_default_branch(self):
        metadata = {"full_name": REPO, "private": True}
        self.get.side_effect = [response(200, metadata), self.public_key]
        self.put.return_value = response(201)
        result = core_setup.push_secrets_and_trigger(SECRETS, token=PAT)
        self.assertTrue(result["secrets_saved"])
        self.assertEqual(result["failed_workflows"], [])
        self.post.assert_not_called()

    def test_failed_dispatch_is_not_retried_or_reported_as_a_secret_failure(self):
        self.put.return_value = response(204)
        self.post.side_effect = requests.Timeout(PAT)
        result = self.provision()
        self.assertTrue(result["secrets_saved"])
        self.assertEqual(result["triggered"], [])
        self.assertEqual(result["failed_workflows"], [WORKFLOW])
        self.assertNotIn(PAT, str(result))
        self.post.assert_called_once()

    def test_public_key_failure_never_writes_or_dispatches(self):
        for key in (response(403), response(200, {"key_id": "", "key": "bad"}), requests.Timeout()):
            with self.subTest(key=key):
                self.get.side_effect = [self.private, key]
                self.assertEqual(set(self.provision()["failed_secrets"]), set(SECRETS))
        self.put.assert_not_called()
        self.post.assert_not_called()

    def test_422_names_failed_secret_and_still_checks_remaining_writes(self):
        self.put.side_effect = [response(422), response(204)]
        result = self.provision()
        self.assertFalse(result["secrets_saved"])
        self.assertEqual(result["failed_secrets"], {"TELEGRAM_TOKEN": "http_422"})
        self.assertEqual(self.put.call_count, 2)
        self.post.assert_not_called()
        self.assertNotIn(PAT, str(result))

    def test_transport_failure_does_not_dispatch(self):
        self.put.side_effect = [requests.Timeout(PAT), response(201)]
        result = self.provision()
        self.assertEqual(result["failed_secrets"], {"TELEGRAM_TOKEN": "write_failed"})
        self.assertNotIn(PAT, str(result))
        self.post.assert_not_called()

    def test_success_uses_expected_urls_no_redirects_and_encrypted_values(self):
        self.put.side_effect = [response(201), response(204)]
        self.post.return_value = response(204)
        result = self.provision()
        self.assertTrue(result["secrets_saved"])
        self.assertEqual(result["triggered"], [WORKFLOW])
        self.assertEqual(result["failed_secrets"], {})
        self.assertEqual([c.args[0] for c in self.get.call_args_list], [API, f"{API}/actions/secrets/public-key"])
        self.assertEqual([c.args[0] for c in self.put.call_args_list], [f"{API}/actions/secrets/{k}" for k in SECRETS])
        self.post.assert_called_once()
        self.assertEqual(self.post.call_args.args, (f"{API}/actions/workflows/{WORKFLOW}/dispatches",))
        self.assertEqual(self.post.call_args.kwargs["json"], {"ref": "release/radar"})
        for request in [*self.get.call_args_list, *self.put.call_args_list, *self.post.call_args_list]:
            self.assertFalse(request.kwargs["allow_redirects"])
            self.assertEqual(request.kwargs["headers"]["Authorization"], f"Bearer {PAT}")
        for request in self.put.call_args_list:
            self.assertEqual(
                request.kwargs["json"],
                {"key_id": "fixture", "encrypted_value": base64.b64encode(b"encrypted-fixture").decode()},
            )


class PdfDefenseTests(unittest.TestCase):
    def test_web_pdf_limits_use_the_field_not_the_filename(self):
        def pdf(pages: int) -> bytes:
            writer = PdfWriter()
            for _ in range(pages):
                writer.add_blank_page(width=200, height=200)
            with io.BytesIO() as data:
                writer.write(data)
                return data.getvalue()

        for field, page_counts, expected_limit in (("cv_file", (15, 22), 15), ("growth_file", (22, 40, 41), 40)):
            for pages in page_counts:
                with (
                    self.subTest(field=field, pages=pages),
                    patch.object(web_setup, "read_saved_resume", return_value=""),
                ):
                    upload = {field: (pdf(pages), "same-name.pdf")}
                    if pages > expected_limit:
                        with self.assertRaisesRegex(ValueError, f"{expected_limit}-page limit"):
                            web_setup._read_profile_uploads(upload)
                    else:
                        expected_heading = "## Growth" if field == "growth_file" else "# Sanitized Professional Profile"
                        self.assertIn(expected_heading, web_setup._read_profile_uploads(upload))

    def test_cli_growth_uses_the_same_page_policy(self):
        fake_pdf = b"%PDF-"
        with (
            patch.object(setup_wizard.os.path, "exists", return_value=True),
            patch("builtins.open", mock_open(read_data=fake_pdf)),
            patch.object(core_setup, "_extract_pdf", return_value="Example text") as extract,
        ):
            setup_wizard.read_and_sanitize_doc("same-name.pdf")
            extract.assert_called_once_with(fake_pdf, max_pages=15)
            extract.reset_mock()
            setup_wizard.read_and_sanitize_doc("same-name.pdf", growth=True)
            extract.assert_called_once_with(fake_pdf, max_pages=40)

    def test_gate_checks_before_starting_worker(self):
        cases = (
            (b"not a PDF", "resume.PDF", "magic"),
            (b"%PDF-", "resume.pdf.exe", "extension"),
            (b"x" * (core_setup.MAX_UPLOAD_BYTES + 1), "resume.pdf", "5 MiB"),
        )
        with patch.object(core_setup.subprocess, "run") as run:
            for raw, name, reason in cases:
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, reason):
                    core_setup.validate_and_extract_upload(raw, name)
            run.assert_not_called()

    def test_timeout_and_worker_failures_are_reported_without_parser_details(self):
        raw = b"%PDF-"
        with patch.object(core_setup.subprocess, "run", side_effect=subprocess.TimeoutExpired([], 10)) as run:
            with self.assertRaisesRegex(ValueError, "time limit"):
                core_setup.validate_and_extract_upload(raw, "resume.PDF")
        self.assertEqual(run.call_args.kwargs["timeout"], core_setup.PDF_TIMEOUT_SECONDS)
        self.assertEqual(run.call_args.kwargs["input"], raw)
        self.assertEqual(run.call_args.kwargs["env"], {})
        self.assertIs(run.call_args.kwargs["stderr"], subprocess.DEVNULL)
        for status, reason in ((1, "Could not read"), (2, "15-page"), (3, "size limit")):
            with self.subTest(status=status), patch.object(
                core_setup.subprocess, "run", return_value=subprocess.CompletedProcess([], status, b"")
            ), self.assertRaisesRegex(ValueError, reason):
                core_setup.validate_and_extract_upload(raw, "resume.PDF")

    def test_pdf_worker_checks_page_count_before_extracting_and_limits_output(self):
        class Buffer:
            def __init__(self, data=b""):
                self.buffer = io.BytesIO(data)

        page = Mock(**{"extract_text.return_value": "ééé"})
        for pages, text_budget, exit_code in (([page] * 16, 512, 2), ([page], 6, 3)):
            with self.subTest(exit_code=exit_code):
                reader = Mock(return_value=Mock(pages=pages))
                page.reset_mock()
                with (
                    patch("pypdf.PdfReader", reader),
                    patch("pypdf.overwrite_configuration") as limits,
                    patch("sys.platform", "darwin"),
                    patch("sys.argv", ["worker", "100", "15", str(text_budget)]),
                    patch("sys.stdin", Buffer(b"%PDF-")),
                    patch("sys.stdout", Buffer()),
                    self.assertRaises(SystemExit) as exc,
                ):
                    exec(core_setup._PDF_WORKER, {})  # noqa: S102
                self.assertEqual(exc.exception.code, exit_code)
                self.assertEqual(page.extract_text.call_count, int(exit_code == 3))
                self.assertIsNone(limits.call_args.kwargs["jbig2dec_binary"])
                self.assertEqual(limits.call_args.kwargs["zlib_maximum_output_length"], 16 * 1024 * 1024)

    def test_parent_sanitizes_worker_output(self):
        result = subprocess.CompletedProcess([], 0, b"contact: someone@example.invalid")
        with patch.object(core_setup.subprocess, "run", return_value=result):
            text = core_setup.validate_and_extract_upload(b"%PDF-", "resume.PdF")
        self.assertIn("[EMAIL_REMOVED]", text)


class WizardDefenseTests(unittest.TestCase):
    def post(self, **fields):
        body = b"".join(
            f'--form\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
            for key, value in fields.items()
        ) + b"--form--\r\n"
        return make_handler(
            "/",
            [("Host", HOST), ("X-Setup-Token", TOKEN), ("Content-Type", "multipart/form-data; boundary=form"),
             ("Content-Length", str(len(body)))],
            body,
        )

    def test_web_local_mode_never_provisions_and_save_never_stores_pat(self):
        for token in ("", PAT):
            with self.subTest(token_supplied=bool(token)), ExitStack() as stack:
                handler = self.post(github_pat=token, run_now="1", lang="en-US")
                stack.enter_context(patch.object(web_setup.os.path, "exists", return_value=False))
                files = stack.enter_context(patch.object(web_setup, "write_resume_text"))
                verify = stack.enter_context(patch.object(web_setup, "verify_private_repo_guard", return_value=True))
                for name in ("update_schedule_cron", "toggle_audit_schedule", "test_telegram"):
                    stack.enter_context(patch.object(web_setup, name))
                push = stack.enter_context(patch.object(web_setup, "push_secrets_and_trigger", return_value={
                    "secrets_saved": False, "failed_secrets": {"TELEGRAM_TOKEN": "http_422"},
                    "triggered": [], "failed_workflows": [],
                }))
                handler.do_POST()
                status, _, text = read_response(handler)
                self.assertEqual(status, 200)
                self.assertNotIn(PAT, text + str(files.mock_calls))
                if token:
                    verify.assert_called_once_with(PAT)
                    self.assertEqual(push.call_args.kwargs, {"token": PAT})
                    self.assertIn("TELEGRAM_TOKEN", text)
                    self.assertIn("No workflows dispatched", text)
                else:
                    verify.assert_not_called()
                    push.assert_not_called()
                    self.assertIn(web_setup.WIZARD_UI_STRINGS["en-US"]["saved"], text)

    def test_web_unverified_token_skips_writes_and_provisioning(self):
        handler = self.post(github_pat=PAT)
        with (
            patch.object(web_setup, "verify_private_repo_guard", return_value=False),
            patch.object(web_setup, "write_resume_text") as files,
            patch.object(web_setup, "push_secrets_and_trigger") as push,
        ):
            handler.do_POST()
        self.assertEqual(read_response(handler)[0], 403)
        files.assert_not_called()
        push.assert_not_called()

    def test_cli_warns_before_prompt_and_empty_answer_does_not_dispatch(self):
        for selection, locale in (("1", "en-US"), ("2", "pt-BR"), ("3", "es-MX")):
            with self.subTest(locale=locale), ExitStack() as stack:
                copy = setup_wizard.PROVISIONING_STRINGS[locale]
                prints = stack.enter_context(patch("builtins.print"))
                answers = iter([selection, "", "", "", "", "", "", "", "1", "123", "", ""])

                def answer(prompt, *, copy=copy, prints=prints, answers=answers):
                    if prompt == copy["pat_run"]:
                        prints.assert_any_call(copy["pat_run_warning"])
                    return next(answers)

                user_input = stack.enter_context(patch("builtins.input", side_effect=answer))
                stack.enter_context(patch("builtins.open", mock_open()))
                stack.enter_context(patch.object(setup_wizard, "read_and_sanitize_doc", return_value=""))
                stack.enter_context(patch.object(setup_wizard, "_read_secret", side_effect=[PAT, "mock-telegram"]))
                stack.enter_context(patch.object(setup_wizard, "verify_private_repo_guard", return_value=True))
                stack.enter_context(patch.object(setup_wizard, "test_telegram", return_value=True))
                stack.enter_context(patch.object(setup_wizard, "update_schedule_cron"))
                stack.enter_context(patch.object(setup_wizard, "toggle_audit_schedule"))
                stack.enter_context(patch.object(setup_wizard, "provisioning_messages", return_value=[]))
                push = stack.enter_context(patch.object(setup_wizard, "push_secrets_and_trigger"))
                setup_wizard.run_wizard()
                user_input.assert_called_with(copy["pat_run"])
                push.assert_called_once_with(
                    {"TELEGRAM_TOKEN": "mock-telegram", "TELEGRAM_CHAT_ID": "123"}, [], token=PAT,
                )

    def test_cli_secret_prompt_does_not_fall_back_to_echo(self):
        with (
            patch.object(setup_wizard.getpass, "getpass", side_effect=setup_wizard.getpass.GetPassWarning),
            self.assertRaises(SystemExit),
        ):
            setup_wizard._read_secret("fixture: ")
