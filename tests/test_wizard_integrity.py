import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import setup_wizard
import web_setup
from test_gemini_consent import multipart
from test_web_publication import BRANCH, CONFIRM, PAT, REPO
from test_web_stage1 import read_response

RESUME = Path("sanitized_resume.md")
PROFILE = Path("user_profile.json")
LIMIT = 256 * 1024


class WizardIntegrityTests(unittest.TestCase):
    def setUp(self):
        workspace = self.enterContext(tempfile.TemporaryDirectory(
            prefix="tmp_rovodev_wizard_", dir=Path(__file__).resolve().parents[1],
        ))
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(workspace)
        for name in ("test_telegram", "test_email", "update_schedule_cron", "toggle_audit_schedule"):
            self.enterContext(patch.object(web_setup, name))
        self.enterContext(patch.object(web_setup, "get_private_publication_target", return_value=(REPO, BRANCH)))
        self.push = self.enterContext(patch.object(web_setup, "push_secrets_and_trigger", return_value={
            "secrets_saved": True, "failed_secrets": {}, "triggered": [],
            "failed_workflows": [], "publication_status": "published",
        }))

    def save(self, *files, publish=False):
        if publish:
            lookup = multipart("/publication-target", fields=(("github_pat", PAT),))
            lookup.do_POST()
            self.assertEqual(read_response(lookup)[0], 200)
            handler = multipart("/", fields=(*CONFIRM, ("github_pat", PAT)), files=files)
            handler.server = lookup.server
        else:
            handler = multipart("/", files=files)
        handler.do_POST()
        return read_response(handler)

    def test_employment_heading_survives_upload_and_drives_saved_experience(self):
        for heading in ("Work Experience", "## **Histórico Profissional**:", "Experiencia Profesional"):
            with self.subTest(heading=heading):
                raw = (f"Summary\n{heading}\nÉlodie Nébula\nFixture Systems | 2018 to 2022\n"
                       "- Built Python automation and maintained Kubernetes.\n"
                       "Projects\n- Practiced Terraform in a sandbox.\n"
                       "Contact: elodie@example.invalid")
                self.assertEqual(self.save(("cv_file", "resume.txt", raw.encode()))[0], 200)
                saved = RESUME.read_text(encoding="utf-8")
                self.assertIn(f"\n{heading}\n[CANDIDATE_NAME_REMOVED]\n", saved)
                self.assertIn("[EMAIL_REMOVED]", saved)
                self.assertNotIn("Élodie", saved)
                self.assertNotIn("elodie@example.invalid", saved)
                self.assertEqual(json.loads(PROFILE.read_bytes())["experience_years"], {
                    "python": 4, "kubernetes": 4, "terraform": 0,
                })

    def test_reopening_and_publishing_preserves_both_uploaded_documents(self):
        cv = ("Élodie Nébula\nWork Experience\nFixture Systems | 2018 to 2022\n" + "\n".join(
            f"- Maintained Python diagnostic scripts and reviewed service reliability report {n:03}."
            for n in range(520)
        ))
        tail = "Final outcome: reduced alert fatigue and mentored the London support team."
        growth = ("Achievements in résumé review\n" + "\n".join(
            f"- Documented support handoffs and recorded the follow-up from incident review {n:03}."
            for n in range(460)
        ) + "\n" + tail)
        self.assertLess(max(len(cv), len(growth)), 60_000)
        self.assertEqual(self.save(("cv_file", "resume.txt", cv.encode()),
                                   ("growth_file", "growth.txt", growth.encode()))[0], 200)
        saved = RESUME.read_text(encoding="utf-8")
        self.assertGreater(len(saved), 60_000)
        self.assertGreater(saved.index(tail), 60_000)
        self.assertEqual(web_setup._read_profile_uploads({}), saved)

        self.assertEqual(self.save(publish=True)[0], 200)
        self.push.assert_called_once()
        _, _, profile_json, resume_text = self.push.call_args.kwargs["publication"]
        self.assertEqual(resume_text, saved)
        self.assertEqual(RESUME.read_bytes(), saved.encode())
        self.assertEqual(PROFILE.read_bytes(), profile_json.encode())

    def test_new_cv_and_growth_each_keep_the_individual_upload_character_cap(self):
        cv = b"- Reviewed support handoff notes.\n" * 2_000
        growth = b"- Documented lessons from a drill.\n" * 2_000
        files = (("cv_file", "resume.txt", cv), ("growth_file", "growth.txt", growth))
        self.assertEqual(self.save(*files)[0], 200)
        self.assertEqual(RESUME.read_bytes(), (
            b"# Sanitized Professional Profile\n\n" + cv[:60_000] + b"\n\n## Growth\n" + growth[:60_000] + b"\n"
        ))

    def test_exact_byte_limit_is_readable_but_oversize_or_invalid_is_rejected(self):
        content = "é" * (LIMIT // 2)
        RESUME.write_bytes(content.encode())
        self.assertEqual(web_setup._read_profile_uploads({}), content)
        PROFILE.write_bytes(b"{}")
        for data in (content.encode() + b"!", b"Invalid UTF-8: \xff", b"Embedded NUL: \0"):
            with self.subTest(byte_count=len(data)):
                RESUME.write_bytes(data)
                self.assertEqual(self.save()[0], 400)
                self.assertEqual(RESUME.read_bytes(), data)
                self.assertEqual(PROFILE.read_bytes(), b"{}")
        self.push.assert_not_called()

    def test_appending_growth_or_resanitizing_can_exceed_limit_without_overwriting(self):
        raw = b"[CANDIDATE_NAME_REMOVED]\nMail: a@b.co\n"
        raw += ("é" * ((LIMIT - len(raw)) // 2 - 1)).encode() + b"\n"
        PROFILE.write_bytes(b"{}")
        RESUME.write_bytes(raw)
        self.assertLessEqual(len(raw), LIMIT)
        self.assertEqual(self.save(("growth_file", "growth.txt", b"- More accomplishments."))[0], 400)
        self.assertEqual(self.save(publish=True)[0], 400)
        self.assertEqual(RESUME.read_bytes(), raw)
        self.assertEqual(PROFILE.read_bytes(), b"{}")
        self.push.assert_not_called()

    def test_cli_rejects_oversized_combination_before_writing(self):
        PROFILE.write_bytes(b"{}")
        RESUME.write_bytes(b"Existing fixture\n")
        upload = Path("large.txt")
        upload.write_text("界" * 50_000, encoding="utf-8")
        with (
            patch("builtins.input", side_effect=["1", str(upload), str(upload)]),
            patch("builtins.print"),
            patch.object(setup_wizard, "_read_secret", return_value=""),
            self.assertRaisesRegex(SystemExit, "256 KiB limit"),
        ):
            setup_wizard.run_wizard()
        self.assertEqual(RESUME.read_bytes(), b"Existing fixture\n")
        self.assertEqual(PROFILE.read_bytes(), b"{}")
