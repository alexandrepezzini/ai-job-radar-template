import importlib.util
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from datetime import date
from unittest.mock import patch

import core_setup
import setup_wizard
import web_setup
from test_gemini_consent import multipart, read_response


class ResumeProfileTests(unittest.TestCase):
    def test_inference_keeps_experience_within_sentence_or_bullet(self):
        skills = core_setup.infer_experience_and_skills(
            "10 years in IT. Python and C#.\n"
            "• SQL: 4 years • Networking and DNS\n"
            "Logs and observability with 2 años de experiencia. Atlassian and SSL.\n"
            "Cloud with 6 anos de experiência. Kubernetes with 12 months."
        )
        self.assertEqual(skills, {
            "python": 0, "c#": 0, "sql": 4, "networking": 0, "dns": 0,
            "logs": 2, "observability": 2, "atlassian": 0, "ssl": 0, "cloud": 6, "kubernetes": 0,
        })
        self.assertEqual(core_setup.infer_experience_and_skills("Unrelated material"), {})

    def test_infers_skills_for_current_role_in_english_portuguese_and_spanish(self):
        samples = (
            "Work Experience\nSupport Engineer | Dec 2023 - Present\n- Supported Jira and Confluence.",
            "Experiência profissional\nEngenheira de Suporte\nDez. de 2023 até atualmente\n• Suporte a Jira.",
            "Experiencia laboral\nIngeniera de soporte\n12/2023 hasta la actualidad\n- Soporte de Jira.",
        )
        for resume in samples:
            with self.subTest(resume=resume):
                self.assertEqual(core_setup.infer_experience_and_skills(resume, today=date(2026, 12, 9))["jira"], 3)

    def test_counts_only_role_skills_and_prefers_explicit_duration(self):
        skills = core_setup.infer_experience_and_skills(
            "## Work Experience\nEngineer | Jan 2020 - Jan 2023\n- Supported Jira and Python.\n"
            "Engineer | Jan 2022 - Jan 2025\n- Supported Jira with Docker (1 year).\n"
            "- Supported Kubernetes.\n\n## Skills\nTerraform\n"
            "## Education\n2020 - 2025\nSQL\n## Growth\nEngineer | 2020 - 2025\n- Git.\n",
            today=date(2026, 12, 9),
        )
        self.assertEqual(skills["python"], 3)
        self.assertEqual(skills["docker"], 1)
        self.assertEqual(skills["kubernetes"], 3)
        for skill in ("terraform", "sql", "git"):
            self.assertEqual(skills[skill], 0)

    def test_merges_same_skill_intervals_without_double_counting(self):
        skills = core_setup.infer_experience_and_skills(
            "Engineer | Jan 2020 - Jan 2023\n- Supported Jira.\n"
            "Engineer | Jan 2022 - Jan 2025\n- Supported Jira.\n"
            "Support Specialist\n- Used Python.\n",
            today=date(2026, 12, 9),
        )
        self.assertEqual(skills["jira"], 5)
        self.assertEqual(skills["python"], 0)

    def test_runtime_profile_reloads_without_inheriting_other_profiles(self):
        spec = importlib.util.spec_from_file_location(
            "isolated_profile_config", Path(core_setup.__file__).with_name("config.py"),
        )
        if spec is None or spec.loader is None:
            self.fail("Could not load isolated config module")
        cfg = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cfg)
        first = {
            "target_titles": ["Platform Engineer"], "career_preset": "support_sre", "target_region": "India",
            "experience_years": {"python": 5}, "utc_offset": 5.5, "min_fit_percent": 80,
            "min_salary_brl": 20000, "min_salary_usd": 4000, "max_job_age_days": 10,
            "start_hour": 9, "end_hour": 18,
        }
        with (
            TemporaryDirectory(prefix="tmp_rovodev_profile_", dir=Path(__file__).resolve().parents[1]) as root,
            patch.object(cfg, "load_registry", return_value={}),
        ):
            profile = Path(root) / "user_profile.json"
            resume = profile.with_name("sanitized_resume.md")
            profile.write_text(json.dumps(first), encoding="utf-8")
            resume.write_text("Platform Engineer\n5 years of Python", encoding="utf-8")
            self.assertEqual(cfg.load_runtime_profile(str(profile)), first)
            self.assertEqual(cfg.LOCAL_UTC_OFFSET, 5.5)
            previous_locations = cfg.ALLOWED_REMOTE_LOCATIONS.copy()
            cfg.load_runtime_profile(str(profile))
            self.assertEqual(cfg.ALLOWED_REMOTE_LOCATIONS, previous_locations)
            self.assertEqual(cfg.EXCLUDE_TITLE_KEYWORDS.count("junior"), 1)

            profile.write_text(
                '{"career_preset":"auto_resume","target_region":"Europe","senior_only":false}', encoding="utf-8",
            )
            resume.write_text("Cloud Security Engineer\n2 years of AWS", encoding="utf-8")
            cfg.load_runtime_profile(str(profile))
            self.assertEqual(cfg.ACTIVE_PRESET, "auto_resume")
            self.assertEqual(cfg.TITLE_KEYWORDS, ["cloud security engineer"])
            self.assertEqual(cfg.USER_EXPERIENCE_YEARS, {"aws": 2, "cloud": 0, "cloud security": 0, "security": 0})
            self.assertNotIn("india", cfg.ALLOWED_REMOTE_LOCATIONS)
            self.assertNotIn("junior", cfg.EXCLUDE_TITLE_KEYWORDS)
            self.assertEqual(cfg.TECH_ANCHORS, [])
            self.assertEqual(cfg.LOCAL_UTC_OFFSET, -3)
            self.assertEqual(
                (cfg.MIN_FIT_PERCENT, cfg.MIN_SALARY_BRL, cfg.MIN_SALARY_USD, cfg.MAX_JOB_AGE_DAYS), (40, 0, 0, 30),
            )
            self.assertEqual((cfg.ALLOWED_START_HOUR, cfg.ALLOWED_END_HOUR), (6, 22))

            profile.write_text(
                '{"career_preset":"auto_resume","target_titles":[],"experience_years":{}}', encoding="utf-8",
            )
            cfg.load_runtime_profile(str(profile))
            self.assertEqual(cfg.TITLE_KEYWORDS, [])
            self.assertEqual(cfg.USER_EXPERIENCE_YEARS, {})

            resume.unlink()
            profile.unlink()
            self.assertEqual(cfg.load_runtime_profile(str(profile)), {})
            self.assertEqual(cfg.RESUME_PROFILE_TEXT, "")
            self.assertEqual(cfg.ACTIVE_PRESET, "general_remote")
            self.assertNotIn("europe", cfg.ALLOWED_REMOTE_LOCATIONS)
            self.assertEqual(cfg.LINKEDIN_BOOLEAN_QUERIES, [])


class ScheduleLabelTests(unittest.TestCase):
    def test_schedule_labels_use_cron_minutes_and_local_weekday(self):
        self.assertEqual(core_setup.schedule_times("2x", 5.5, "en-US"), ("12:17, 22:17", "17:47, 03:47"))
        self.assertEqual(
            core_setup.schedule_times("weekly", 14, "pt-BR"), ("segunda-feira às 12:17", "terça-feira às 02:17"),
        )
        self.assertEqual(core_setup.schedule_times("weekly", -12, "en-US"), ("Monday at 12:17", "Monday at 00:17"))

    def test_web_preserves_fractional_offset_and_renders_cron_times(self):
        with patch.object(web_setup, "_read_saved_profile", return_value={"utc_offset": 5.5, "frequency": "weekly"}):
            html = web_setup.render_html("token", "nonce")
        self.assertIn('<option value="5.5" selected>UTC+5:30', html)
        self.assertIn("Monday at 12:17 UTC", html)
        self.assertIn("Monday at 17:47", html)
        self.assertNotIn("Mondays 09:00", html)

    def test_daily_schedule_times_include_fixed_utc_and_fractional_local_times(self) -> None:
        self.assertEqual(
            core_setup.schedule_times("4x", 5.5, "en-US"),
            ("00:17, 06:17, 12:17, 18:17", "05:47, 11:47, 17:47, 23:47"),
        )
        self.assertEqual(
            core_setup.schedule_times("12x", 5.5, "en-US"),
            (
                "00:17, 02:17, 04:17, 06:17, 08:17, 10:17, 12:17, 14:17, 16:17, 18:17, 20:17, 22:17",
                "05:47, 07:47, 09:47, 11:47, 13:47, 15:47, 17:47, 19:47, 21:47, 23:47, 01:47, 03:47",
            ),
        )

    def test_local_web_displays_saved_frequencies_and_localized_names(self) -> None:
        for locale, four_daily, every_two_hours in (
            ("en-US", "Four times daily", "Every two hours"),
            ("pt-BR", "Quatro vezes por dia", "A cada duas horas"),
            ("es-MX", "Cuatro veces al día", "Cada dos horas"),
        ):
            for freq in ("4x", "12x", "weekly"):
                with (
                    self.subTest(locale=locale, freq=freq),
                    patch.object(web_setup, "_read_saved_profile", return_value={"schedule": freq, "utc_offset": 5.5}),
                    patch.object(web_setup.os.path, "exists", return_value=False),
                ):
                    page = web_setup.render_html("token", "nonce", locale)
                    options = page.split('<select id="freq"', 1)[1].split("</select>", 1)[0]
                    self.assertIn(f'<option value="{freq}" selected>', options)
                    self.assertIn(four_daily, options)
                    self.assertIn(every_two_hours, options)
                    self.assertIn('aria-describedby="schedule-help"', options)
                    self.assertIn(web_setup.WIZARD_UI_STRINGS[locale]["schedule_help"], page)

    def test_fractional_offset_parser(self):
        for value, expected in (("5.5", 5.5), ("UTC+5:30", 5.5), ("-03:30", -3.5), ("UTC+5:45", 5.75)):
            with self.subTest(value=value):
                self.assertEqual(core_setup.parse_utc_offset(value), expected)
        for value in ("nan", "inf", "-12.5", "14.25", "UTC+05:60"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                core_setup.parse_utc_offset(value)


class WizardPersistenceTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix="tmp_rovodev_profile_", dir=Path(__file__).resolve().parents[1])
        self.addCleanup(directory.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(directory.name)
        self.resume = Path("sanitized_resume.md")
        self.profile = Path("user_profile.json")
        self.text = "Platform Engineer\n4 years of Python. SQL and networking."

    def test_web_and_cli_persist_same_resume_inference_and_offset(self):
        with (
            patch("builtins.input", side_effect=["1", "resume.txt", "", "", "", "", "UTC+5:30", "2x", "", "", ""]),
            patch("builtins.print") as output,
            patch.object(setup_wizard, "read_and_sanitize_doc", side_effect=[self.text, ""]),
            patch.object(setup_wizard, "_read_secret", return_value=""),
            patch.object(setup_wizard, "test_telegram", return_value=True),
        ):
            setup_wizard.run_wizard()
        cli_profile = json.loads(self.profile.read_text(encoding="utf-8"))
        self.assertIn("12:17, 22:17 UTC | Local (UTC+5:30): 17:47, 03:47", str(output.call_args_list))
        self.profile.unlink()
        with patch.object(web_setup, "test_telegram", return_value=True):
            handler = multipart("/", fields=(("utc_offset", "5.5"), ("freq", "2x")))
            handler.do_POST()
        self.assertEqual(read_response(handler)[0], 200)
        web_profile = json.loads(self.profile.read_text(encoding="utf-8"))
        self.assertEqual(web_profile["experience_years"], {"python": 4, "sql": 0, "networking": 0})
        self.assertEqual(web_profile["target_titles"], ["platform engineer"])
        self.assertEqual(web_profile["utc_offset"], 5.5)
        self.assertEqual(web_profile["career_preset"], "auto_resume")
        for key in ("experience_years", "target_titles", "utc_offset", "career_preset", "frequency", "schedule"):
            self.assertEqual(web_profile[key], cli_profile[key])
        self.assertEqual(web_profile["schedule"], "2x")

    def test_web_saves_frequency_and_updates_workflow_cron(self) -> None:
        workflow = Path(".github/workflows/job_monitor.yml")
        workflow.parent.mkdir(parents=True)
        original = "on:\n  schedule:\n    - cron: '17 12 * * *'\n  workflow_dispatch:\n"
        self.resume.write_text(self.text, encoding="utf-8")
        for freq, cron in (("4x", "17 0,6,12,18 * * *"), ("12x", "17 */2 * * *"), ("weekly", "17 12 * * 1")):
            with self.subTest(freq=freq), patch.object(web_setup, "test_telegram", return_value=True):
                workflow.write_text(original, encoding="utf-8")
                handler = multipart("/", fields=(("utc_offset", "5.5"), ("freq", freq)))
                handler.do_POST()
                self.assertEqual(read_response(handler)[0], 200)
                profile = json.loads(self.profile.read_text(encoding="utf-8"))
                self.assertEqual((profile["schedule"], profile["frequency"], profile["utc_offset"]), (freq, freq, 5.5))
                self.assertEqual(workflow.read_text(encoding="utf-8"), original.replace("17 12 * * *", cron))

    def test_cli_and_web_offer_the_same_presets(self):
        with (
            patch("builtins.input", side_effect=["1", "resume.txt", "", "3", "", "", "", "", "", "", ""]) as cli,
            patch("builtins.print"),
            patch.object(setup_wizard, "read_and_sanitize_doc", side_effect=[self.text, ""]),
            patch.object(setup_wizard, "_read_secret", return_value=""),
            patch.object(setup_wizard, "test_telegram", return_value=True),
        ):
            setup_wizard.run_wizard()
        html = web_setup.render_html("token", "nonce")
        options = html.split('<select id="career_preset"', 1)[1].split("</select>", 1)[0]
        preset_prompt = cli.call_args_list[3].args[0]
        for index, (preset, label) in enumerate(setup_wizard.CAREER_PRESET_LABELS.items(), 1):
            self.assertIn(f'<option value="{preset}"', options)
            self.assertIn(f"[{index}] {setup_wizard.STRINGS['en-US'][label]}", preset_prompt)
        profile = json.loads(self.profile.read_text(encoding="utf-8"))
        self.assertEqual(profile["career_preset"], "software_eng")
        self.assertEqual(profile["target_titles"], [])

    def test_cli_reads_api_credentials_and_app_password_with_hidden_input(self):
        with (
            patch("builtins.input", side_effect=["1", "", "", "", "", "", "", "", "2", "fixture@invalid", "y"]),
            patch("builtins.print"),
            patch.object(setup_wizard.getpass, "getpass", side_effect=["", "mock app password", "mock Gemini key"])
            as hidden,
            patch.object(setup_wizard, "test_email", return_value=True) as notify,
        ):
            setup_wizard.run_wizard()
        self.assertEqual(hidden.call_count, 3)
        notify.assert_called_once_with("fixture@invalid", "mockapppassword")
        saved = self.profile.read_text(encoding="utf-8")
        for value in ("mock", "fixture@invalid"):
            self.assertNotIn(value, saved)

    def test_cli_heading_honors_no_color_and_redirected_stdout(self):
        with patch.object(setup_wizard.sys.stdout, "isatty", return_value=True) as tty:
            with patch.dict(os.environ, {}, clear=True):
                self.assertIn("\x1b[", setup_wizard._heading("Setup"))
            with patch.dict(os.environ, {"NO_COLOR": "1"}):
                self.assertEqual(setup_wizard._heading("Setup"), "Setup")
            tty.return_value = False
            self.assertEqual(setup_wizard._heading("Setup"), "Setup")

    def test_invalid_web_offset_does_not_replace_profile_or_resume(self):
        self.profile.write_text('{"utc_offset":5.5}', encoding="utf-8")
        self.resume.write_text(self.text, encoding="utf-8")
        with patch.object(web_setup, "test_telegram") as notify:
            handler = multipart(
                "/", fields=(("utc_offset", "NaN"),), files=(("cv_file", "resume.txt", b"should not be saved"),),
            )
            handler.do_POST()
        self.assertEqual(read_response(handler)[0], 400)
        notify.assert_not_called()
        self.assertEqual(self.profile.read_text(encoding="utf-8"), '{"utc_offset":5.5}')
        self.assertEqual(self.resume.read_text(encoding="utf-8"), self.text)
