import json
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import web_setup
from test_gemini_consent import multipart
from test_web_stage1 import read_response

REPO = "example-org/private.radar"
BRANCH = "release/radar"
PAT = "mock-pat"  # noqa: S105
CONFIRM = (("publish_profile", "1"), ("publication_repo", REPO), ("publication_branch", BRANCH))


class WebPublicationTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.lookup = stack.enter_context(
            patch.object(web_setup, "get_private_publication_target", return_value=(REPO, BRANCH))
        )
        self.saved_profile = stack.enter_context(patch.object(web_setup, "_read_saved_profile", return_value={}))
        self.resume = stack.enter_context(
            patch.object(web_setup, "_read_profile_uploads", return_value="Engineer\nMail: fixture@example.invalid")
        )
        self.write = stack.enter_context(patch.object(web_setup, "write_resume_text"))
        self.verify_secrets = stack.enter_context(patch.object(web_setup, "verify_private_repo_guard"))
        self.push = stack.enter_context(patch.object(web_setup, "push_secrets_and_trigger"))
        self.draft = stack.enter_context(
            patch.object(
                web_setup,
                "generate_ats_resume_suggestion",
                return_value=(True, "Draft ready", "draft-only fixture"),
            )
        )
        for name in ("update_schedule_cron", "toggle_audit_schedule", "test_telegram", "test_email"):
            stack.enter_context(patch.object(web_setup, name))

    def verify_destination(self):
        lookup = multipart("/publication-target", fields=(("github_pat", PAT), ("lang", "en-US")))
        lookup.do_POST()
        return lookup

    def test_repository_url_confirms_only_the_configured_destination(self) -> None:
        for value, expected in (
            (f'https://github.com/{REPO}.git/', 200),
            ('https://github.com/user/private-radar', 403),
            ('https://github.com/AlexandrePezzini/AI-Job-Radar-Template.git', 400),
            ('https://github.com.example.test/user/my-radar', 400),
        ):
            with self.subTest(value=value):
                self.lookup.reset_mock()
                handler = multipart('/publication-target', fields=(('github_pat', PAT), ('github_repository', value)))
                handler.do_POST()
                self.assertEqual(read_response(handler)[0], expected)
                if expected == 400:
                    self.lookup.assert_not_called()

    def test_lookup_returns_only_target_with_no_profile_access_or_mutation(self):
        handler = self.verify_destination()
        status, headers, body = read_response(handler)
        self.assertEqual(status, 200)
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(json.loads(body), {"repo": REPO, "branch": BRANCH})
        self.lookup.assert_called_once_with(PAT)
        self.assertNotIn(PAT, str(handler.server.publication_target))
        self.saved_profile.assert_not_called()
        self.resume.assert_not_called()
        self.write.assert_not_called()
        self.push.assert_not_called()

    def test_unverified_lookup_does_not_expose_an_unverified_target(self):
        self.lookup.return_value = None
        handler = self.verify_destination()
        status, _, body = read_response(handler)
        self.assertEqual(status, 403)
        self.assertEqual(set(json.loads(body)), {"error"})
        self.assertIsNone(handler.server.publication_target)
        self.push.assert_not_called()

    def test_publish_requires_a_session_lookup_and_exact_confirmed_target_and_pat(self):
        lookup = self.verify_destination()
        for server, override in ((None, {}), (lookup.server, {"publication_repo": "different/repo"}),
                                 (lookup.server, {"publication_branch": "main"}),
                                 (lookup.server, {"github_pat": "different-pat"}),
                                 (lookup.server, {"github_pat": ""})):
            with self.subTest(override=override, has_session=server is not None):
                fields = dict((*CONFIRM, ("github_pat", PAT), ("run_now", "1")), **override)
                save = multipart("/", fields=tuple(fields.items()))
                if server is not None:
                    save.server = server
                save.do_POST()
                self.assertEqual(read_response(save)[0], 409)
        self.write.assert_not_called()
        self.push.assert_not_called()

    def test_confirmed_publication_passes_only_sanitized_saved_files_and_optional_workflows(self):
        for consent, run, status in (("0", "0", "published"), ("0", "1", "published"), ("1", "1", "failed")):
            with self.subTest(consent=consent, run=run, status=status):
                self.write.reset_mock()
                lookup = self.verify_destination()
                save = multipart("/", fields=(*CONFIRM, ("github_pat", PAT), ("lang", "en-US"),
                                              ("run_now", run), ("gemini_opt_in", consent),
                                              ("optimize_resume", "1"), ("cred_id", "notification-token")))
                save.server = lookup.server
                save.server.optimized_preview = "preview-only fixture"
                self.push.return_value = {"secrets_saved": True, "failed_secrets": {}, "triggered": [],
                                          "failed_workflows": [], "publication_status": status}
                save.do_POST()
                code, _, body = read_response(save)
                self.assertEqual(code, 200)
                self.assertIsNone(save.server.publication_target)
                self.assertEqual(save.server.optimized_preview, "")
                self.verify_secrets.assert_not_called()
                args, kwargs = self.push.call_args
                workflows = [] if run == "0" else ["job_monitor.yml"]
                if run == "1" and consent == "1":
                    workflows.append("weekly_audit.yml")
                self.assertEqual(args[1], workflows)
                self.assertEqual(kwargs["token"], PAT)
                repo, branch, profile, resume = kwargs["publication"]
                self.assertEqual((repo, branch), (REPO, BRANCH))
                self.assertEqual({call.args[0]: call.args[1] for call in self.write.call_args_list},
                                 {Path("user_profile.json"): profile, Path("sanitized_resume.md"): resume})
                self.assertIn("[EMAIL_REMOVED]", resume)
                for private in (PAT, "fixture@example.invalid", "notification-token", "draft-only", "preview-only"):
                    self.assertNotIn(private, profile + resume + body)
                self.assertIn("Profile files published" if status == "published" else "No workflows dispatched", body)
