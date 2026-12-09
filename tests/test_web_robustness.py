import json
import unittest
from unittest.mock import patch

import web_setup
from test_gemini_consent import multipart
from test_web_stage1 import HOST, TOKEN, make_handler, read_response


class WebRobustnessTests(unittest.TestCase):
    def test_role_discovery_sends_only_settings_to_the_worker(self):
        handler = multipart("/discover-roles", fields=(
            ("titles", "Support Engineer"), ("geo", "Brazil"), ("gemini_key", "fixture-only"),
        ), files=(("cv_file", "resume.txt", b"3 years of Jira support."),))
        result = {"suggestions": [], "sources": [{"name": "Fixture", "jobs": 1, "status": "partial"}]}
        with (
            patch.object(web_setup, "_read_saved_profile", return_value={}),
            patch.object(web_setup.subprocess, "run") as worker,
            patch.object(web_setup.SetupHandler, "_save") as save,
        ):
            worker.return_value.returncode = 0
            worker.return_value.stdout = json.dumps(result).encode()
            handler.do_POST()
        save.assert_not_called()
        status, _, body = read_response(handler)
        self.assertEqual((status, json.loads(body)), (200, result))
        options = worker.call_args.kwargs
        payload = json.loads(options["input"])
        self.assertEqual(payload["experience_years"].get("jira"), 3)
        self.assertEqual(payload["target_titles"], ["Support Engineer"])
        self.assertNotIn(b"fixture-only", options["input"])
        self.assertNotIn(b"3 years of Jira support", options["input"])
        self.assertEqual(options["env"], {})
        self.assertFalse(handler.server.role_search_lock.locked())

    def test_main_binds_loopback_and_closes_on_interrupt(self):
        with (
            patch.object(web_setup, "SetupServer") as server_class,
            patch.object(web_setup.webbrowser, "open") as browser,
            patch("builtins.print"),
        ):
            server = server_class.return_value.__enter__.return_value
            server.server_port = 8765
            server.setup_token = TOKEN
            server.serve_forever.side_effect = KeyboardInterrupt
            web_setup.main()
        server_class.assert_called_once_with(("127.0.0.1", 8765))
        server_class.return_value.__exit__.assert_called_once_with(None, None, None)
        browser.assert_called_once_with(f"http://{HOST}/?token={TOKEN}")

    def test_unexpected_post_exception_uses_selected_locale_and_hides_detail(self):
        handler = multipart("/", fields=(("lang", "es-MX"),))
        private_detail = "private fixture detail"
        with (
            patch.object(web_setup, "_read_saved_profile", side_effect=RuntimeError(private_detail)),
            self.assertLogs("web_setup", level="WARNING") as logs,
        ):
            handler.do_POST()
        status, headers, body = read_response(handler)
        self.assertEqual(status, 500)
        self.assertEqual(headers["content-language"], "es-MX")
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(json.loads(body)["error"], web_setup._setup_strings("es-MX")["setup_save_failed"])
        self.assertNotIn(private_detail, body + str(logs.output))
        self.assertFalse(handler.server.mutation_lock.locked())

    def test_get_failure_falls_back_to_browser_and_hides_exception_details(self):
        handler = make_handler(f"/?token={TOKEN}", [("Host", HOST), ("Accept-Language", "pt-BR")])
        with (
            patch.object(web_setup, "_read_saved_profile", return_value={"language": []}),
            patch.object(web_setup, "render_html", side_effect=OSError(TOKEN)),
            self.assertLogs("web_setup", level="WARNING") as logs,
        ):
            handler.do_GET()
        status, headers, body = read_response(handler)
        self.assertEqual(status, 500)
        self.assertEqual(headers["content-language"], "pt-BR")
        self.assertNotIn(TOKEN, body + str(logs.output))

    def test_oversized_upload_is_localized_without_reading_body(self):
        handler = make_handler("/", [("Host", HOST), ("X-Setup-Token", TOKEN),
                                    ("Accept-Language", "es-MX"), ("Content-Length", str(17 * 1024 * 1024))])
        handler.do_POST()
        status, headers, body = read_response(handler)
        self.assertEqual(status, 413)
        self.assertEqual(headers["content-language"], "es-MX")
        self.assertIn("16 MB", json.loads(body)["error"])
        handler.rfile.read.assert_not_called()

    def test_preview_stream_sends_progress_and_final_result(self):
        handler = multipart("/optimize-resume-only", fields=(("gemini_opt_in", "1"), ("progress_stream", "1")))

        def generate(key, *, on_progress, **kwargs):
            on_progress("gemini_retrying")
            self.assertIn(b'"gemini_retrying"', handler.wfile.getvalue())
            on_progress("gemini_fallback")
            return True, "Ready", "Example draft"

        with (
            patch.object(web_setup, "_read_saved_profile", return_value={}),
            patch.object(web_setup, "_read_profile_uploads", return_value="Sample résumé"),
            patch.object(web_setup, "generate_ats_resume_suggestion", side_effect=generate),
        ):
            handler.do_POST()
        status, headers, body = read_response(handler)
        self.assertEqual(status, 200)
        self.assertIn("application/x-ndjson", headers["content-type"])
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual([json.loads(line) for line in body.splitlines()], [
            {"progress": "gemini_retrying"},
            {"progress": "gemini_fallback"},
            {"ok": True, "message": "Ready", "content": "Example draft"},
        ])
        self.assertEqual(handler.server.optimized_preview, "Example draft")

    def test_late_preview_cannot_overwrite_newer_preview(self):
        older = multipart("/optimize-resume-only", fields=(("gemini_opt_in", "1"), ("gemini_key", "first")))
        newer = multipart("/optimize-resume-only", fields=(("gemini_opt_in", "1"), ("gemini_key", "second")))
        newer.server = older.server

        def generate(key, **kwargs):
            self.assertFalse(older.server.mutation_lock.locked())
            if key == "first":
                newer.do_POST()
            return True, "Ready", key

        with (
            patch.object(web_setup, "_read_saved_profile", return_value={}),
            patch.object(web_setup, "_read_profile_uploads", return_value="Sample résumé"),
            patch.object(web_setup, "generate_ats_resume_suggestion", side_effect=generate),
        ):
            older.do_POST()
        self.assertEqual(read_response(newer)[0], 200)
        self.assertEqual(read_response(older)[0], 409)
        self.assertEqual(older.server.optimized_preview, "second")
