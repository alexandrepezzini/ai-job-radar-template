import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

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
        self.resolve_models = self.enterContext(
            patch.object(audit, "resolve_gemini_models", return_value=["mock-model"])
        )
        self.post = self.enterContext(patch.object(audit.mv.SESSION, "post"))
        titles = ["Support Engineer", *[f"Existing Role {i}" for i in range(13)]]
        PROFILE_PATH.write_bytes(json.dumps({"target_titles": titles}, indent=4).encode() + b"\n")
        self.profile_before = PROFILE_PATH.read_bytes()

    def reply(self, text):
        self.post.return_value = Mock(
            status_code=200,
            **{"json.return_value": {"candidates": [{"content": {"parts": [{"text": text}]}}]}},
        )
        return audit.analyze_with_gemini("Test weekly report")

    def proposals(self):
        return json.loads(audit.PENDING_ROLES_PATH.read_text(encoding="utf-8"))

    def test_analysis_queues_only_bounded_role_strings_and_preserves_profile(self):
        advice = "Audit commentary\n" + json.dumps(
            {
                "suggested_roles": [
                    None,
                    42,
                    ["Nested Role"],
                    {"title": "Object Role"},
                    "SUPPORT ENGINEER",
                    " Cloud Engineer ",
                    "CLOUD ENGINEER",
                    "x" * 61,
                    "Short\nRole",
                    "QA",
                    "Ingénieur Réseau",
                    "Platform Engineer",
                    "Fourth Valid Role",
                ]
            }
        )

        self.assertEqual(self.reply(advice), advice)
        self.assertEqual(
            self.proposals(),
            {
                "suggested_roles": [
                    "cloud engineer",
                    "ingénieur réseau",
                    "platform engineer",
                ]
            },
        )
        self.assertEqual(PROFILE_PATH.read_bytes(), self.profile_before)
        self.resolve_models.assert_called_once()
        self.post.assert_called_once()

    def test_no_proposals_preserve_pending_batch_and_later_batch_replaces_it(self):
        self.reply('{"suggested_roles": ["Platform Engineer"]}')
        before = audit.PENDING_ROLES_PATH.read_bytes()
        self.post.reset_mock()
        with patch.object(audit.os, "replace") as replace:
            with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
                self.assertEqual(audit.analyze_with_gemini("Test weekly report"), "")
            self.post.assert_not_called()
            for advice in (
                "No role suggestions",
                '{"suggested_roles": "Not a list"}',
                '{"suggested_roles": [null,]}',
                '{"suggested_roles": []}',
                '{"suggested_roles": ["Support Engineer"]}',
            ):
                with self.subTest(advice=advice):
                    self.assertEqual(self.reply(advice), advice)
                    self.assertEqual(audit.PENDING_ROLES_PATH.read_bytes(), before)
            replace.assert_not_called()
        self.reply('{"suggested_roles": ["Cloud Engineer"]}')
        self.assertEqual(self.proposals(), {"suggested_roles": ["cloud engineer"]})
        self.assertEqual(PROFILE_PATH.read_bytes(), self.profile_before)

    def test_missing_or_invalid_profile_never_creates_proposal_state(self):
        PROFILE_PATH.unlink()
        advice = '{"suggested_roles": ["Platform Engineer"]}'
        self.assertEqual(self.reply(advice), advice)
        self.assertFalse(audit.PENDING_ROLES_PATH.parent.exists())
        self.assertFalse(PROFILE_PATH.exists())
        for profile in (b"{", b"[]", b'{"target_titles": "wrong type"}'):
            with self.subTest(profile=profile):
                PROFILE_PATH.write_bytes(profile)
                self.assertEqual(self.reply(advice), advice)
                self.assertFalse(audit.PENDING_ROLES_PATH.parent.exists())
                self.assertEqual(PROFILE_PATH.read_bytes(), profile)

    def test_failed_replace_preserves_previous_batch_and_removes_temporary_file(self):
        self.reply('{"suggested_roles": ["Platform Engineer"]}')
        before = audit.PENDING_ROLES_PATH.read_bytes()
        self.resolve_models.return_value = ["mock-model", "unused-model"]
        self.post.reset_mock()
        with patch.object(audit.os, "replace", side_effect=OSError("failed write")):
            with self.assertRaises(OSError):
                self.reply('{"suggested_roles": ["Cloud Engineer"]}')
        self.post.assert_called_once()
        self.assertEqual(audit.PENDING_ROLES_PATH.read_bytes(), before)
        self.assertEqual(list(audit.PENDING_ROLES_PATH.parent.iterdir()), [audit.PENDING_ROLES_PATH])
        self.assertEqual(PROFILE_PATH.read_bytes(), self.profile_before)
