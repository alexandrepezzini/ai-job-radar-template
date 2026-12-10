import json
import unittest
from pathlib import Path
from unittest.mock import patch

import core_setup
import web_setup
from test_gemini_consent import multipart
from test_web_stage1 import read_response


FOOTER = (
    "Exported from 00000000-0000-4000-8000-000000000001\n"
    "by 123456:00000000-0000-4000-8000-000000000002 on 2026-12-10 16:02:14.123456 UTC"
)
CV = ("cv_file", "resume.pdf", b"%PDF-synthetic")
GROWTH = ("growth_file", "growth.md", f"Fixture achievement\n\n{FOOTER}\nEmail: test@example.invalid".encode())


class OfflineReviewTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(patch.object(web_setup, "_read_saved_profile", return_value={}))
        self.saved_resume = self.enterContext(patch.object(web_setup, "read_saved_resume", return_value=""))
        self.extract = self.enterContext(patch.object(core_setup, "_extract_pdf", return_value=(
            "Support Engineer\nEmail: cv@example.invalid\nexported_from_atlassian_cloud\n" + "x" * 70_000
        )))
        self.write = self.enterContext(patch.object(web_setup, "write_resume_text"))
        self.notify = self.enterContext(patch.object(web_setup, "test_telegram"))
        self.optimize = self.enterContext(patch.object(web_setup, "generate_ats_resume_suggestion"))
        for name in ("update_schedule_cron", "toggle_audit_schedule", "push_secrets_and_trigger"):
            self.enterContext(patch.object(web_setup, name))

    def test_metadata_removal_preserves_prose_and_markdown(self) -> None:
        content = (f"support engineer\n\n{FOOTER} exported_from_atlassian_cloud\n"
                   "Exported from an older role on Friday\n"
                   "- Keep exported_from_atlassian_cloud_extra\nEmail: test@example.invalid")
        clean = core_setup.validate_and_extract_upload(content.encode(), "growth.md")
        self.assertEqual(clean, "support engineer\n\nExported from an older role on Friday\n"
                                "- Keep exported_from_atlassian_cloud_extra\nEmail: [EMAIL_REMOVED]")

    def test_preview_is_separate_redacted_bounded_and_write_free(self) -> None:
        status, _, body = self.post("/preview-roles", files=(CV, GROWTH))
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertIn("Support Engineer", result["roles"])
        self.assertTrue(result["review_id"])
        self.assertLessEqual(len(result["reviews"]["cv_file"]), core_setup.RESUME_MAX_CHARS)
        self.assertEqual(result["reviews"]["growth_file"], "Fixture achievement\n\nEmail: [EMAIL_REMOVED]")
        self.assertIn("[EMAIL_REMOVED]", result["reviews"]["cv_file"])
        self.assertNotIn("example.invalid", body)
        self.assertNotIn("exported_from_atlassian_cloud", body)
        self.extract.assert_called_once_with(CV[2], max_pages=core_setup.RESUME_PDF_MAX_PAGES)
        self.write.assert_not_called()
        self.optimize.assert_not_called()
        self.notify.assert_not_called()

    def test_save_uses_sanitized_edits_for_both_uploads(self) -> None:
        receipt = self.receipt(files=(CV, GROWTH))
        status, _, _ = self.post("/", files=(CV, GROWTH), fields=(
            ("review_id", receipt),
            ("review_cv_file", "backend engineer\n5 years of Python & SQL\nEmail: new@example.invalid\n"
             + "z" * 70_000),
            ("review_growth_file", f"observabilidade: ação\n{FOOTER}\n8 years of Jira\n<user>"),
        ))
        self.assertEqual(status, 200)
        resume, profile = self.write.call_args_list
        self.assertEqual(resume.args[0], Path("sanitized_resume.md"))
        text = resume.args[1]
        cv, growth = text.split("\n\n## Growth\n")
        self.assertLessEqual(len(cv.removeprefix("# Sanitized Professional Profile\n\n")), core_setup.RESUME_MAX_CHARS)
        self.assertIn("5 years of Python &amp; SQL\nEmail: [EMAIL_REMOVED]", cv)
        self.assertEqual(growth, "observabilidade: ação\n8 years of Jira\n[PROMPT_INJECTION_BLOCKED]\n")
        self.assertNotIn("example.invalid", text)
        self.assertEqual(json.loads(profile.args[1])["experience_years"], {"python": 5, "sql": 5, "jira": 8})

    def test_save_rejects_unbound_edits_and_mismatched_selection(self) -> None:
        receipt = self.receipt(files=(CV, GROWTH))
        for fields, files in (
            ((("review_cv_file", "edited text"),), (CV, GROWTH)),
            ((("review_id", receipt), ("review_cv_file", "edited text")), (CV,)),
            ((("review_id", receipt), ("review_cv_file", "edited text")), (CV, (*GROWTH[:2], b"replacement"))),
        ):
            with self.subTest(files=len(files), fields=len(fields)):
                self.assertEqual(self.post("/", files=files, fields=fields)[0], 409)
        self.write.assert_not_called()
        self.notify.assert_not_called()

    def test_growth_only_preview_excludes_saved_cv_and_is_bound_to_it(self) -> None:
        self.saved_resume.return_value = "existing profile"
        status, _, body = self.post("/preview-roles", files=(GROWTH,))
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(set(result["reviews"]), {"growth_file"})
        self.assertNotIn("existing profile", body)
        fields = (("review_id", result["review_id"]), ("review_growth_file", ""))
        self.saved_resume.return_value = "new base profile"
        self.assertEqual(self.post("/", files=(GROWTH,), fields=fields)[0], 409)
        self.write.assert_not_called()
        self.saved_resume.return_value = "existing profile"
        self.assertEqual(self.post("/", files=(GROWTH,), fields=fields)[0], 200)
        self.assertEqual(self.write.call_args_list[0].args[1], "existing profile\n")

    def test_invalid_upload_returns_no_review(self) -> None:
        status, _, body = self.post("/preview-roles", files=(CV, ("growth_file", "fake.pdf", b"not-a-pdf")))
        self.assertEqual(status, 400)
        self.assertEqual(set(json.loads(body)), {"error"})
        self.write.assert_not_called()

    def post(
        self, path: str, *, files: tuple[tuple[str, str, bytes], ...], fields: tuple[tuple[str, str], ...] = (),
    ) -> tuple[int, dict[str, str], str]:
        handler = multipart(path, files=files, fields=fields)
        handler.do_POST()
        status, headers, body = read_response(handler)
        return int(status), dict(headers), str(body)

    def receipt(self, *, files: tuple[tuple[str, str, bytes], ...]) -> str:
        status, _, body = self.post("/preview-roles", files=files)
        self.assertEqual(status, 200)
        return str(json.loads(body)["review_id"])
