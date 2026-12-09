import io
import os
import shutil
import subprocess
import unittest
from contextlib import redirect_stderr
from unittest.mock import Mock, patch

import requests

import core_setup
import job_monitor
import resume_optimizer
import telegram_commands
import weekly_audit
from i18n import PRIVACY_STRINGS


REPO = "fictional-owner/fictional.radar"
TOKEN = "dummy-test-token"
PAT = "github_pat_mock_fixture"
ACTIONS = {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": REPO, "GITHUB_TOKEN": TOKEN}


def response(status, data=None):
    return Mock(status_code=status, **{"json.return_value": data})


class PrivacyGuardTests(unittest.TestCase):
    def test_only_confirmed_private_repository_proceeds(self):
        invalid_json = Mock(status_code=200, **{"json.side_effect": ValueError()})
        cases = {
            "missing response": None,
            "redirect": response(301, {"private": True}),
            "forbidden": response(403),
            "not found": response(404),
            "rate limited": response(429),
            "server error": response(500),
            "invalid JSON": invalid_json,
            "null JSON": response(200),
            "array JSON": response(200, [{"private": True}]),
            "missing field": response(200, {}),
            "public": response(200, {"private": False}),
            "integer": response(200, {"private": 1}),
            "string": response(200, {"private": "true"}),
            "internal visibility": response(200, {"private": True, "visibility": "internal"}),
        }
        with patch.dict(os.environ, ACTIONS, clear=True):
            for name, result in cases.items():
                with self.subTest(name=name), patch.object(core_setup.requests, "get", return_value=result):
                    with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as exc:
                        core_setup.enforce_private_actions_guard()
                    self.assertEqual(exc.exception.code, 2)
                    self.assertIn(PRIVACY_STRINGS["en-US"]["privacy_guard_abort"], err.getvalue())
                    self.assertNotIn(TOKEN, err.getvalue())

            with patch.object(core_setup.requests, "get", return_value=response(200, {
                "private": True, "full_name": REPO,
            })) as get:
                core_setup.enforce_private_actions_guard()
            get.assert_called_once_with(
                f"https://api.github.com/repos/{REPO}",
                headers={"Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json"},
                timeout=10,
                allow_redirects=False,
            )

    def test_network_failure_stops_actions(self):
        with patch.dict(os.environ, ACTIONS, clear=True), redirect_stderr(io.StringIO()):
            with patch.object(core_setup.requests, "get", side_effect=requests.Timeout), self.assertRaises(SystemExit):
                core_setup.enforce_private_actions_guard()

    def test_missing_or_unusable_actions_inputs_do_not_call_api(self):
        cases = (
            {"GITHUB_TOKEN": ""},
            {"GITHUB_TOKEN": " "},
            {"GITHUB_REPOSITORY": ""},
            {"GITHUB_REPOSITORY": "fictional-owner/fictional-radar?extra=yes"},
            {"GITHUB_REPOSITORY": core_setup.TEMPLATE_REPO.upper()},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides), patch.dict(os.environ, {**ACTIONS, **overrides}, clear=True):
                with patch.object(core_setup.requests, "get") as get, redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        core_setup.enforce_private_actions_guard()
                get.assert_not_called()

    def test_actions_guard_does_not_run_locally(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(core_setup.requests, "get") as get:
            core_setup.enforce_private_actions_guard()
        get.assert_not_called()

    def test_setup_rejects_missing_or_relative_git_without_running_it(self) -> None:
        for executable in (None, "local-bin/git"):
            with (
                self.subTest(executable=executable),
                patch.object(shutil, "which", return_value=executable),
                patch.object(core_setup.subprocess, "check_output", return_value=f"git@github.com:{REPO}.git".encode())
                as git,
                patch.object(requests.Session, "get") as get,
                redirect_stderr(io.StringIO()),
            ):
                self.assertFalse(core_setup.verify_private_repo_guard(PAT))
                git.assert_not_called()
                get.assert_not_called()

    def test_setup_fails_without_origin_and_localizes_explanation(self):
        with (
            patch.dict(os.environ, {"LANG": "pt_BR.UTF-8"}, clear=True),
            patch.object(core_setup.subprocess, "check_output", side_effect=subprocess.CalledProcessError(2, "git")),
            patch.object(requests.Session, "get") as get,
            redirect_stderr(io.StringIO()) as err,
        ):
            self.assertFalse(core_setup.verify_private_repo_guard(PAT))
        get.assert_not_called()
        self.assertIn(PRIVACY_STRINGS["pt-BR"]["privacy_guard_setup"], err.getvalue())
        self.assertNotIn(PAT, err.getvalue())

    def test_setup_accepts_private_github_origins_with_an_explicit_pat(self):
        for origin in (f"https://github.com/{REPO}.git", f"git@github.com:{REPO}.git", f"ssh://git@github.com/{REPO}"):
            with (
                self.subTest(origin=origin),
                patch.object(shutil, "which", return_value=os.path.abspath("git-fixture")) as which,
                patch.object(core_setup.subprocess, "check_output", return_value=origin.encode()) as git,
                patch.object(requests.Session, "get", return_value=response(200, {
                    "private": True, "full_name": REPO,
                })) as get,
            ):
                self.assertTrue(core_setup.verify_private_repo_guard(PAT))
                which.assert_called_once_with("git")
                git.assert_called_once_with(
                    [os.path.abspath("git-fixture"), "remote", "get-url", "origin"],
                    stderr=subprocess.DEVNULL, timeout=5,
                )
                get.assert_called_once_with(
                    f"https://api.github.com/repos/{REPO}",
                    headers={"Authorization": f"Bearer {PAT}", "Accept": "application/vnd.github+json"},
                    timeout=10,
                    allow_redirects=False,
                )

    def test_setup_does_not_use_ambient_credentials(self):
        with (
            patch.dict(os.environ, {"GH_TOKEN": PAT, "GITHUB_TOKEN": PAT}, clear=True),
            patch.object(core_setup.subprocess, "check_output") as git,
            patch.object(requests.Session, "get") as get,
            redirect_stderr(io.StringIO()),
        ):
            self.assertFalse(core_setup.verify_private_repo_guard())
            self.assertFalse(core_setup.verify_private_repo_guard(None))
            self.assertFalse(core_setup.verify_private_repo_guard(TOKEN))
        git.assert_not_called()
        get.assert_not_called()

    def test_setup_denies_unconfirmed_repositories(self):
        for result in (response(403), response(500), response(200, {"private": False})):
            with (
                self.subTest(status=result.status_code),
                patch.object(core_setup, "get_github_repo", return_value=REPO),
                patch.object(requests.Session, "get", return_value=result) as get,
                redirect_stderr(io.StringIO()),
            ):
                self.assertFalse(core_setup.verify_private_repo_guard(PAT))
                get.assert_called_once()

    def test_actions_entry_points_abort_before_private_data_access_or_deletion(self):
        runners = (
            job_monitor.run_monitor,
            weekly_audit.run_weekly_audit,
            telegram_commands.process_commands,
            resume_optimizer.generate_ats_resume_suggestion,
        )
        env = {**ACTIONS, "GEMINI_API_KEY": "mock-key", "TELEGRAM_TOKEN": "mock-token", "TELEGRAM_CHAT_ID": "123"}
        with patch.dict(os.environ, env, clear=True):
            with patch.object(core_setup.requests, "get", return_value=response(200, {"private": False})):
                for run in runners:
                    with self.subTest(run=run.__name__), redirect_stderr(io.StringIO()):
                        with patch("builtins.open") as read_file, patch("os.remove") as remove:
                            with self.assertRaises(SystemExit) as exc:
                                run()
                        self.assertEqual(exc.exception.code, 2)
                        read_file.assert_not_called()
                        remove.assert_not_called()
