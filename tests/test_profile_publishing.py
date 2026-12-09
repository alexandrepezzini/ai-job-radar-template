import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import MagicMock, Mock, call, patch

import requests
from nacl import encoding, public

import core_setup

REPO = "example-org/private.radar"
BRANCH = "release/radar#1"
BRANCH_PATH = "release/radar%231"
PAT = "github_pat_publication_fixture"  # noqa: S105
API = f"https://api.github.com/repos/{REPO}"
WORKFLOW = "job_monitor.yml"
HEAD, BASE_TREE, TREE, COMMIT = (char * 40 for char in "abcd")
PROFILE = '{"target_titles": ["Support Engineer"]}\n'
RESUME = "Résumé\n\nTechnical support experience.\n"
PUBLICATION = (REPO, BRANCH, PROFILE, RESUME)
SECRETS = {"TELEGRAM_CHAT_ID": "123456"}


def response(status, data=None):
    return Mock(status_code=status, **{"json.return_value": data})


def ref(sha, *, branch=BRANCH, object_type="commit"):
    return {"ref": f"refs/heads/{branch}", "object": {"type": object_type, "sha": sha}}


class ProfilePublicationTests(unittest.TestCase):
    def setUp(self):
        self.session = MagicMock()
        session_factory = self.enterContext(patch.object(core_setup, "_provisioning_session"))
        session_factory.return_value.__enter__.return_value = self.session
        self.origin = self.enterContext(patch.object(core_setup, "get_github_repo", return_value=REPO))
        self.metadata = {"full_name": REPO.upper(), "private": True, "visibility": "private", "default_branch": BRANCH}
        public_key = public.PrivateKey.generate().public_key.encode(encoding.Base64Encoder).decode()
        self.secret_key = response(200, {"key_id": "fixture", "key": public_key})
        self.read_ref_url = f"{API}/git/ref/heads/{BRANCH_PATH}"
        self.write_ref_url = f"{API}/git/refs/heads/{BRANCH_PATH}"
        self.dispatch_url = f"{API}/actions/workflows/{WORKFLOW}/dispatches"
        self.options = {
            "headers": {"Authorization": f"Bearer {PAT}", "Accept": "application/vnd.github+json"},
            "timeout": 10,
            "allow_redirects": False,
        }
        self.session.put.return_value = response(204)
        self.session.patch.return_value = response(200, ref(COMMIT))

    def set_api_responses(self, *, head=None, commit=None, tree=None, created_commit=None, confirmed_ref=None):
        self.session.get.side_effect = [
            response(200, self.metadata),
            self.secret_key,
            response(200, ref(HEAD)) if head is None else head,
            response(200, {"sha": HEAD, "tree": {"sha": BASE_TREE}}) if commit is None else commit,
            response(200, ref(COMMIT)) if confirmed_ref is None else confirmed_ref,
        ]
        self.session.post.side_effect = [
            response(201, {"sha": TREE}) if tree is None else tree,
            response(201, {"sha": COMMIT}) if created_commit is None else created_commit,
            response(204),
        ]

    def publish(self, *, publication=PUBLICATION, token=PAT, workflows=(WORKFLOW,)):
        return core_setup.push_secrets_and_trigger(SECRETS, list(workflows), token=token, publication=publication)

    def assert_publication_blocked(self, result, *, secrets_saved):
        self.assertEqual(result["publication_status"], "failed")
        self.assertEqual(result["secrets_saved"], secrets_saved)
        self.assertEqual(result["triggered"], [])
        self.assertEqual(result["failed_workflows"], [WORKFLOW])
        self.assertNotIn(self.dispatch_url, [item.args[0] for item in self.session.post.call_args_list])

    def test_target_uses_only_explicit_pat_and_verified_origin_default_branch(self):
        self.session.get.return_value = response(200, self.metadata)
        self.assertIsNone(core_setup.get_private_publication_target(""))
        self.origin.assert_not_called()
        self.session.get.assert_not_called()
        self.assertEqual(core_setup.get_private_publication_target(PAT), (REPO, BRANCH))
        self.session.get.assert_called_once_with(API, **self.options)

    def test_target_rejects_unverified_repository_or_unsafe_default_branch(self):
        for change in (
            {"private": False}, {"visibility": "internal"}, {"full_name": "example-org/other"},
            {"default_branch": None}, {"default_branch": "refs/heads/main"}, {"default_branch": "x" * 1025},
        ):
            with self.subTest(change=change):
                self.session.get.return_value = response(200, {**self.metadata, **change})
                self.assertIsNone(core_setup.get_private_publication_target(PAT))
        for origin in (core_setup.TEMPLATE_REPO, ""):
            with self.subTest(origin=origin):
                self.session.reset_mock()
                self.origin.return_value = origin
                self.assertIsNone(core_setup.get_private_publication_target(PAT))
                self.session.get.assert_not_called()

    def test_reverifies_target_before_writes_and_blocks_changed_branch_or_privacy(self):
        for change in ({"default_branch": "new-branch"}, {"private": False}, {"full_name": "other/radar"}):
            with self.subTest(change=change):
                self.session.reset_mock()
                self.session.get.side_effect = [
                    response(200, self.metadata), response(200, {**self.metadata, **change}),
                ]
                target = core_setup.get_private_publication_target(PAT)
                self.assertEqual(target, (REPO, BRANCH))
                if target is None:
                    self.fail("Expected a verified publication target")
                result = self.publish(publication=(*target, PROFILE, RESUME))
                self.assert_publication_blocked(result, secrets_saved=False)
                self.assertEqual(self.session.mock_calls, [call.get(API, **self.options)] * 2)

    def test_refuses_a_different_origin_even_if_private(self):
        different_repo = "example-org/different"
        self.origin.return_value = different_repo
        self.session.get.return_value = response(200, {**self.metadata, "full_name": different_repo})
        self.assert_publication_blocked(self.publish(), secrets_saved=False)
        self.session.get.assert_called_once_with(f"https://api.github.com/repos/{different_repo}", **self.options)
        self.session.put.assert_not_called()
        self.session.post.assert_not_called()
        self.session.patch.assert_not_called()

    def test_writes_only_two_root_files_in_one_commit_after_secrets_and_before_dispatch(self):
        self.set_api_responses()
        result = self.publish()
        self.assertEqual(result, {
            "secrets_saved": True, "failed_secrets": {}, "publication_status": "published",
            "triggered": [WORKFLOW], "failed_workflows": [],
        })
        secret_request = self.session.put.call_args.kwargs["json"]
        self.assertEqual(set(secret_request), {"key_id", "encrypted_value"})
        self.assertNotIn(SECRETS["TELEGRAM_CHAT_ID"], secret_request.values())
        tree = {
            "base_tree": BASE_TREE,
            "tree": [
                {"path": "user_profile.json", "mode": "100644", "type": "blob", "content": PROFILE},
                {"path": "sanitized_resume.md", "mode": "100644", "type": "blob", "content": RESUME},
            ],
        }
        self.assertEqual(self.session.mock_calls, [
            call.get(API, **self.options),
            call.get(f"{API}/actions/secrets/public-key", **self.options),
            call.put(f"{API}/actions/secrets/TELEGRAM_CHAT_ID", json=secret_request, **self.options),
            call.get(self.read_ref_url, **self.options),
            call.get(f"{API}/git/commits/{HEAD}", **self.options),
            call.post(f"{API}/git/trees", json=tree, **self.options),
            call.post(
                f"{API}/git/commits",
                json={"message": "Publish Job Radar profile", "tree": TREE, "parents": [HEAD]},
                **self.options,
            ),
            call.patch(self.write_ref_url, json={"sha": COMMIT, "force": False}, **self.options),
            call.get(self.read_ref_url, **self.options),
            call.post(self.dispatch_url, json={"ref": BRANCH}, **self.options),
        ])

    def test_publication_without_dispatch_and_legacy_secrets_only(self):
        self.set_api_responses()
        result = self.publish(workflows=())
        self.assertEqual(result["publication_status"], "published")
        self.assertEqual(result["triggered"], [])
        self.assertEqual(self.session.post.call_count, 2)

        self.session.reset_mock()
        self.session.get.side_effect = [response(200, self.metadata), self.secret_key]
        result = self.publish(publication=None, workflows=())
        self.assertEqual(result, {"secrets_saved": True, "failed_secrets": {}, "triggered": [], "failed_workflows": []})
        self.session.post.assert_not_called()
        self.session.patch.assert_not_called()

    def test_secret_failure_prevents_git_data_calls(self):
        self.set_api_responses()
        self.session.put.return_value = response(403)
        result = self.publish()
        self.assert_publication_blocked(result, secrets_saved=False)
        self.assertEqual(result["failed_secrets"], {"TELEGRAM_CHAT_ID": "http_403"})
        self.assertEqual(self.session.get.call_count, 2)
        self.session.post.assert_not_called()
        self.session.patch.assert_not_called()

    def test_invalid_or_oversized_content_is_rejected_before_writes(self):
        for profile, resume in (
            ("[]", RESUME), ('{"value": NaN}', RESUME), ("{", RESUME),
            (PROFILE, " \n"), (PROFILE, "payload\0"), (PROFILE, "\ud800"),
            (PROFILE, "é" * (128 * 1024 + 1)), ('{"text":"' + "x" * (256 * 1024) + '"}', RESUME),
        ):
            with self.subTest(profile_length=len(profile), resume_length=len(resume)):
                self.session.reset_mock()
                self.set_api_responses()
                result = self.publish(publication=(REPO, BRANCH, profile, resume))
                self.assert_publication_blocked(result, secrets_saved=False)
                self.assertEqual(self.session.mock_calls, [call.get(API, **self.options)])

    def test_git_data_failure_stops_at_failing_request(self):
        for overrides, reads, posts in (
            ({"head": response(302)}, 3, 0),
            ({"head": response(200, ref(HEAD, branch="other"))}, 3, 0),
            ({"head": response(200, ref(HEAD, object_type="tag"))}, 3, 0),
            ({"commit": response(200, {"sha": HEAD, "tree": {"sha": "invalid"}})}, 4, 0),
            ({"tree": response(201, [])}, 4, 1),
            ({"created_commit": response(403)}, 4, 2),
        ):
            with self.subTest(reads=reads, posts=posts):
                self.session.reset_mock()
                self.set_api_responses(**overrides)
                self.assert_publication_blocked(self.publish(), secrets_saved=True)
                self.assertEqual(self.session.get.call_count, reads)
                self.assertEqual(self.session.post.call_count, posts)
                self.session.patch.assert_not_called()

    def test_non_fast_forward_or_ref_update_denial_is_not_retried(self):
        for status in (302, 403, 409, 422):
            with self.subTest(status=status):
                self.session.reset_mock()
                self.set_api_responses()
                self.session.patch.return_value = response(status)
                result = self.publish()
                self.assert_publication_blocked(result, secrets_saved=True)
                self.assertEqual(result["failed_secrets"], {})
                self.session.patch.assert_called_once_with(
                    self.write_ref_url, json={"sha": COMMIT, "force": False}, **self.options,
                )
                self.assertEqual(self.session.get.call_count, 4)
                self.assertEqual(self.session.post.call_count, 2)

    def test_confirmation_must_read_the_expected_commit_without_leaking_details(self):
        sensitive_error = f"{PAT} {PROFILE} {RESUME}"
        for confirmation in (
            response(200, ref(HEAD)), response(200, ref(COMMIT, branch="other")),
            response(200, ref(COMMIT, object_type="tag")), response(404),
            Mock(status_code=200, **{"json.side_effect": ValueError(sensitive_error)}),
            requests.Timeout(sensitive_error),
        ):
            with self.subTest(type=type(confirmation).__name__):
                self.session.reset_mock()
                self.set_api_responses(confirmed_ref=confirmation)
                with redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr:
                    result = self.publish()
                self.assert_publication_blocked(result, secrets_saved=True)
                self.assertEqual(stdout.getvalue() + stderr.getvalue(), "")
                self.assertNotIn(PAT, str(result))
                self.assertNotIn(PROFILE, str(result))
                self.assertNotIn(RESUME, str(result))
                self.session.patch.assert_called_once()
                self.assertEqual(self.session.get.call_count, 5)

    def test_dispatch_failure_does_not_change_successful_publication(self):
        self.set_api_responses()
        self.session.post.side_effect = [response(201, {"sha": TREE}), response(201, {"sha": COMMIT}), response(403)]
        result = self.publish()
        self.assertEqual(result["publication_status"], "published")
        self.assertEqual(result["failed_workflows"], [WORKFLOW])
        self.assertTrue(result["secrets_saved"])
        self.assertEqual(result["triggered"], [])
