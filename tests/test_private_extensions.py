"""Synthetic offline checks for the private-repository extension."""

import contextlib
import io
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import job_monitor
import resume_optimizer
import weekly_audit
from matches_export import read_snapshot, write_matches
from scripts import configure_private_mode as private_mode


class PrivateExtensionTests(TestCase):
    def test_public_template_precedes_input_reads(self) -> None:
        template = "git@github.com:AlexandrePezzini/AI-Job-Radar-Template.git"
        with (
            patch.object(private_mode, "_git_origin", return_value=template),
            patch.object(private_mode, "_verify_private_origin") as verify,
            patch.object(private_mode, "_read_upload") as read_upload,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertNotEqual(private_mode.main(["--connections", "fixture.csv"]), 0)
            verify.assert_not_called()
            read_upload.assert_not_called()

    def test_import_and_unredacted_save(self) -> None:
        with TemporaryDirectory() as folder, contextlib.chdir(folder):
            Path("user_profile.json").write_text('{"notification_channel":"none","gemini_opt_in":true}')
            Path("Connections.csv").write_text(
                "Notes: Synthetic fixture\n\nFirst Name,Last Name,Company,Email Address\n"
                + "".join(f"Person,{index},Example Works,ignored@example.test\n" for index in range(11))
            )
            raw = "Fictional Applicant\nfictional@example.test\n"
            Path("resume.txt").write_text(raw)
            with (
                patch.object(private_mode, "_git_origin", return_value="https://github.com/example/private.git"),
                patch.object(private_mode, "_verify_private_origin", return_value=True),
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                self.assertEqual(private_mode.main([
                    "--connections", "Connections.csv", "--resume", "resume.txt", "--no-redact",
                ]), 0)
            saved = json.loads(Path("user_profile.json").read_text())
            self.assertTrue(saved["unredacted_resume"])
            self.assertEqual(saved["network_connections"], {"Example Works": 11})
            self.assertEqual(saved["network_connection_names"]["Example Works"], [f"Person {i}" for i in range(10)])
            self.assertEqual(saved["notification_channel"], "none")
            self.assertNotIn("ignored@example.test", json.dumps(saved))
            self.assertEqual(Path("sanitized_resume.md").read_text(), resume_optimizer.UNREDACTED_RESUME_HEADER + raw)
            self.assertIn("Warning", out.getvalue())
            self.assertNotIn("fictional@example.test", out.getvalue())

    def test_unredacted_marker_blocks_gemini_even_without_profile_flag(self) -> None:
        with TemporaryDirectory() as folder, contextlib.chdir(folder), patch.dict(os.environ, {
            "GEMINI_API_KEY": "synthetic-test-value", "GITHUB_ACTIONS": "false",
        }):
            profile = Path("user_profile.json")
            profile.write_text('{"gemini_opt_in":true,"unredacted_resume":true}')
            with (
                patch.object(weekly_audit, "resolve_gemini_models") as weekly_models,
                patch.object(resume_optimizer, "resolve_gemini_models") as optimizer_models,
            ):
                self.assertEqual(weekly_audit.analyze_with_gemini("Synthetic report"), [])
                optimized = resume_optimizer.generate_ats_resume_suggestion(
                    profile_text="Synthetic preview", gemini_opt_in=True,
                )
                self.assertFalse(optimized[0])
                profile.write_text('{"gemini_opt_in":true}')
                Path("sanitized_resume.md").write_text(
                    resume_optimizer.UNREDACTED_RESUME_HEADER + "synthetic@example.test"
                )
                self.assertEqual(weekly_audit.analyze_with_gemini("Synthetic report"), [])
                self.assertFalse(resume_optimizer.generate_ats_resume_suggestion()[0])
                weekly_models.assert_not_called()
                optimizer_models.assert_not_called()

    def test_alert_and_snapshot_names(self) -> None:
        row = {"company": "Example Works Inc", "title": "Engineer", "url": "https://example.test/jobs/1",
               "location": "Remote", "source": "Example"}
        fit = {"fit_percent": 80, "top_ats": [], "missing": []}
        contacts = {"Example Works": ["Fictional <b>Person</b>"]}
        with (
            patch.object(job_monitor.cfg, "NETWORK_CONNECTIONS", {"Example Works": 18}),
            patch.object(job_monitor, "_telegram_post", return_value=True) as post,
        ):
            self.assertTrue(job_monitor.send_telegram("test", "chat", row, fit, "-", "-", connection_names=contacts))
            self.assertIn("Fictional &lt;b&gt;Person&lt;/b&gt;", post.call_args.args[2])
            self.assertIn("18", post.call_args.args[2])
            item = (80, "job", row["company"], row["title"], row, fit, "-", "-")
            self.assertIn("Fictional <b>Person</b>", job_monitor._job_digest_line(item, connection_names=contacts))
            self.assertNotIn("Fictional", job_monitor._job_digest_line(item))
        with TemporaryDirectory() as folder:
            snapshot = Path(folder) / "latest_matches.json"
            now = datetime(2026, 1, 1, tzinfo=UTC)
            write_matches(snapshot, [{**row, "id": "1" * 64, "fit_percent": 80,
                                      "connection_names": contacts["Example Works"], "connection_count": 18}], now=now)
            match, = read_snapshot(snapshot, "matches")["matches"]
            self.assertEqual(match["connection_names"], contacts["Example Works"])
            self.assertEqual(match["connection_count"], 18)
            write_matches(snapshot, [], now=now, connection_details=lambda _: (0, []))
            self.assertNotIn("connection_names", read_snapshot(snapshot, "matches")["matches"][0])

    def test_browser_names_use_text_only(self) -> None:
        source = (Path(__file__).resolve().parents[1] / "docs/jobs-viewer.mjs").read_text()
        self.assertRegex(source, r"textContent\s*=.*connectionNames")
        self.assertNotIn("innerHTML", source)
