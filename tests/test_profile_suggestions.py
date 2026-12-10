"""Offline Node tests for the browser profile suggestion and LinkedIn helpers."""

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

import config

MODULE_URL = (Path(__file__).resolve().parents[1] / "docs" / "profile-suggestions.mjs").as_uri()


class BrowserProfileSuggestionsTests(unittest.TestCase):
    def run_js(self, checks: str) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node.js is required to exercise the browser profile helpers")
            return
        script = (
            'import assert from "node:assert/strict";\n'
            f'import {{ suggestProfile, buildLinkedInSearch, SKILL_VOCABULARY }} from "{MODULE_URL}";\n'
            'globalThis.fetch = () => { throw new Error("Unexpected network request"); };\n'
            + checks
        )
        # Only the discovered Node binary and synthetic source strings are used, without a shell.
        result = subprocess.run(  # noqa: S603
            [node, "--input-type=module", "-"],
            input=script, capture_output=True, text=True, timeout=10, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_requires_title_evidence_and_does_not_infer_seniority_or_tenure(self) -> None:
        self.run_js(r"""
assert.deepEqual(suggestProfile(''), { titles: [], experienceYears: {} });
assert.throws(() => suggestProfile({ text: 'Experience' }), TypeError);
const result = suggestProfile(`
Summary
I partnered with a senior support engineer and want to become a cloud architect.
Education
Software Engineer
Projects
Platform Engineer | 2021–2023
Professional Experience
Senior Support Engineer | Example Org | 2018–Present
Supported Linux across the organization.
* Paired with a Security Analyst
SUPPORT   ENGINEER
Support Engineer
## Other
Data Engineer
`, new Date('2026-01-01T00:00:00Z'));
assert.deepEqual(result.titles, ['senior support engineer', 'support engineer']);
assert.equal(result.experienceYears.linux, 8);
assert.deepEqual(suggestProfile(`
Cargo: Analista de Suporte
Empresa de Exemplo
Ingeniera de Software | 2020 a presente
`).titles, ['analista de suporte', 'ingeniera de software']);
assert.deepEqual(suggestProfile(`
Support Engineer 2020–2023
Data Analyst (Jan 2024 – Present)
Platform Engineer | Example Org | February 2021 – 2025
`).titles, ['support engineer', 'data analyst', 'platform engineer']);
assert.deepEqual(suggestProfile(`
Cloud Architect
Seeking a role as a Software Engineer.
2018–2024
- Support Engineer | 2020–2023
Experience
Senior Support Engineer needed
Hired a Site Reliability Engineer
Example Engineers
`).titles, []);
""")

    def test_titles_use_structural_evidence_without_mining_prose(self) -> None:
        self.run_js(r"""
assert.deepEqual(suggestProfile(`
# Experience
* Support Engineer | 2021-2024
- Site Reliability Engineer | Example Co
- Cloud Architect at heart
- Worked with a Cloud Architect
Skills
- Platform Engineer
`).titles, ['support engineer', 'site reliability engineer']);
assert.deepEqual(suggestProfile(`
Support Engineer | [EMAIL_REMOVED]
Jira=3
`).titles, ['support engineer']);
assert.deepEqual(suggestProfile(`
- Software Engineer | 2020-2023
Summary
Platform Engineer | [EMAIL_REMOVED]
`).titles, []);
""")

    def test_explicit_skill_years_and_role_evidence_remain_distinct(self) -> None:
        self.run_js(r"""
const { experienceYears } = suggestProfile(`
Work Experience
Support Engineer | Example Org | 2016–2024
Built systems with AWS, SQL Server, and RESTful APIs.
Maintained Python and Jira for the team for 10 years.
Skills
Linux: 4 years; K8s (3 years)
3 years of Kubernetes
5 years of Amazon Web Services
Java = 2
API: 11 años
Docker: 1.5 years
Splunk: 3-5 years
Terraform: 3+ years
Security: 99 years
Oracle: 2 years
Oracle: 6 years
Reactjs\u0301 and Cloudflare
Node.js = 0
Javascript and Dockerfile
`);
assert.deepEqual(experienceYears, {
  support: 0, aws: 5, 'sql server': 8, 'rest api': 8, python: 0, jira: 0,
  linux: 4, kubernetes: 3, java: 2, api: 11, docker: 0, splunk: 0,
  terraform: 3, security: 0, oracle: 0, node: 0,
});
""")

    def test_tenure_from_employer_headers_and_work_bullets_after_redaction(self) -> None:
        self.run_js(r"""
const {redactText} = await import(new URL('./docs/profile-data.mjs', `file://${process.cwd()}/`));
const cv = `Experiência profissional
Example Studio | 01/2019 - 01/2021
- Developed Python services and automated deployment.
Example Lab
Jan 2021 - Jan 2024
- Desenvolveu serviços em Python.
Example Part-time | 2022 – 2023
- Used Python.
Example Short | Dez 2024 - Atual
- Used Linux.
Summary
Docker
`;
const redacted = redactText(cv + '\nPhone: 212-555-0182');
assert.ok(redacted.includes('01/2019 - 01/2021'));
assert.ok(redacted.includes('Dez 2024 - Atual'));
assert.ok(!redacted.includes('212-555-0182'));
const now = new Date('2025-03-01T00:00:00Z');
const {experienceYears} = suggestProfile(redacted, now);
assert.equal(experienceYears.python, 5);
assert.equal(experienceYears.linux, 1);
assert.equal(experienceYears.docker, 0);
assert.equal(suggestProfile(`${redacted}\nPython (3 years)`, now).experienceYears.python, 3);
""")

    def test_multiline_linkedin_export_infers_tenure_after_redaction(self) -> None:
        self.run_js(r"""
const {prepareReviewText} = await import(new URL('./docs/profile-data.mjs', `file://${process.cwd()}/`));
const cv = `Contact
fixture@example.test
Top Skills
Python
Docker
Jira
Summary
Worked with Terraform in a course.
Experience
Senior Support Engineer
Example Company · Full-time
May 2023 - Present (3 years 8 months)
São Paulo, Brazil (Remote)
Working with Jira to resolve customer incidents.
Provided technical support for services running on Linux.
Developed and maintained integrations using Python and Docker.
Maintained deployment docs for the team, but did not use Terraform.
Maintained Python services and partnered with an Oracle team.
Supported deployments after completing a Splunk course.
Developed systems as needed, but rarely used K8s.
Example Consulting
Platform Engineer
Enero de 2024 hasta noviembre de 2025 (1 año y 10 meses)
Herramientas: Python
Example Studio
Analista de Suporte
jan. de 2022 até abr. de 2023 · 1 ano e 3 meses
- Desenvolveu serviços em Python.
Example Short
Software Engineer
nov. de 2026 – o momento (1 mês)
- Used React.
Education
Jan 2018 - 2022
Tools: SIEM`;
const {text} = prepareReviewText(cv, true, 60000);
const now = new Date('2026-12-10T00:00:00Z');
const {titles, experienceYears} = suggestProfile(text, now);
assert.deepEqual(titles, ['senior support engineer', 'platform engineer', 'analista de suporte']);
assert.equal(experienceYears.docker, 3);
assert.equal(experienceYears.jira, 3);
assert.equal(experienceYears.linux, 3);
assert.equal(experienceYears.python, 4); // 43 + 15 months, ignoring the overlapping role.
assert.equal(experienceYears.react, 1);
for (const name of ['terraform', 'oracle', 'splunk', 'kubernetes', 'siem']) {
  assert.equal(experienceYears[name], 0, name);
}
assert.equal(suggestProfile(`${text}\nSkills\nDocker: 4+ years`, now).experienceYears.docker, 4);
""")

    def test_broad_dated_attribution_with_employment_and_semantic_boundaries(self) -> None:
        self.run_js(r"""
const now = new Date('2026-01-01T00:00:00Z');
const {titles, experienceYears: years} = suggestProfile(`
Histórico profissional
Customer Advocate
Example Studio · Tempo integral
mar. de 2018 até mar. de 2022
Lisboa, Portugal (Remoto)
- Administered Jira and analyzed production logs.
- Responsável por troubleshooting em Linux.
- Tech stack: Docker, REST APIs and AWS.
- Familiar with Oracle; learning Splunk.
- Coordinated with the team that uses Terraform.
- Supported React during a six-month rotation.
- Investigated incidents in SIEM and K8s for a short pilot.
- Maintained APIs for a company with Java expertise.
Professional Development:
- Used Node.js.
Experiencia laboral:
Analista de Soporte | Example Lab
2020-03 hasta 2023-03
- Diagnóstico de incidentes en Linux y SQL.
- Utilicé Python para automatizar tareas.
- Herramientas: Jira.
- Colaboré con el equipo de Security.
Education & Certifications:
Example Academy | 2019 - 2024
- Used networking.
# Growth
Experience
Cloud Architect | 2020 - 2025
- Used Observability.
`, now);
assert.deepEqual(titles, ['analista de soporte']); // Broad attribution need not guess a title.
for (const name of ['jira', 'linux']) assert.equal(years[name], 5, name);
for (const name of ['logs', 'troubleshooting', 'docker', 'rest api', 'aws', 'api']) {
  assert.equal(years[name], 4, name);
}
for (const name of ['sql', 'python']) assert.equal(years[name], 3, name);
for (const name of ['oracle', 'splunk', 'terraform', 'react', 'siem', 'kubernetes', 'java', 'node',
    'security', 'networking', 'observability']) assert.equal(years[name], 0, name);
""")

    def test_parenthetical_role_duration_is_metadata_not_skill_tenure(self) -> None:
        self.run_js(r"""
const now = new Date('2026-12-10T00:00:00Z');
const text = `Experience
Analista de Suporte (mai. de 2025 até o momento) (9 anos)
- Trabalhou com Linux, mas não com Docker.
- Tecnologias: SQL;
- Ferramentas: Jira
- Docker = 4+
- Docker: 3–5 years
- Terraform: 36+ years
- Node.js (0+ years)
- Python (4+ years); 5 years of Python
- 4+ años de React`;
const {experienceYears: years} = suggestProfile(text, now);
assert.equal(years.linux, 0); // Negated line is ambiguous as a whole.
assert.equal(years.jira, 1); // The dates, not the label, are authoritative.
assert.equal(years.docker, 0);
assert.equal(years.terraform, 0);
assert.equal(years.node, 0);
assert.equal(years.python, 0); // Conflicting explicit claims remain unknown.
assert.equal(years.react, 4);
assert.equal(
  suggestProfile(`Experience\nMay 2023 - Present (3 years 8 months)\nUsed Jira.`, now).experienceYears.jira, 0,
);
""")

    def test_skill_tenure_unions_localized_role_intervals_and_prefers_explicit_years(self) -> None:
        self.run_js(r"""
const result = suggestProfile(`
Experiência profissional
Analista de Suporte | Example Org | 2018 - 2022
- Ferramentas: Jira, Linux e K8s
Engenheira de Software | Example Studio | 2020 até 2024
- Usou Jira e Kubernetes.
Ingeniera de Software | Example Lab
2024 a presente
- Usó Linux, K8s y Docker.
Skills
Jira: 2 years
`, new Date('2026-01-01T00:00:00Z'));
assert.equal(result.experienceYears.kubernetes, 8);
assert.equal(result.experienceYears.linux, 6);
assert.equal(result.experienceYears.docker, 2);
assert.equal(result.experienceYears.jira, 2);
assert.deepEqual(result.titles, ['analista de suporte', 'engenheira de software', 'ingeniera de software']);
assert.equal(suggestProfile(`
Work Experience
Software Engineer | Jan 2022 - Jul 2023
- Used Python.
Platform Engineer | Enero de 2024 hasta Julio de 2025
- Worked with Python.
`, new Date('2026-01-01T00:00:00Z')).experienceYears.python, 3);
const ongoing = suggestProfile(`
Experience
Software Engineer | 2024 - Present
- Used Python.
Analista de Suporte | 2024 até o momento
- Ferramentas: Jira
Ingeniera de Software | 2024 hasta la actualidad
- Herramientas: Docker
Platform Engineer | 2020 - 2021
- Used Linux.
`, new Date('2026-01-01T00:00:00Z'));
assert.equal(ongoing.titles.length, 3);
assert.equal(ongoing.experienceYears.python, 2);
assert.equal(ongoing.experienceYears.jira, 2);
assert.equal(ongoing.experienceYears.docker, 2);
assert.equal(ongoing.experienceYears.linux, 1);
""")

    def test_skill_tenure_rejects_unscoped_or_ambiguous_evidence(self) -> None:
        self.run_js(r"""
const {experienceYears} = suggestProfile(`
Summary
Used Java since 2015.
Experience
Software Engineer | 2020 - Present
- Built systems with AWS, SQL Server, and RESTful APIs.
- Migrated from Oracle to Python.
- Partnered with a Jira team.
- Used Splunk for six months.
- Used Linux only briefly.
- Used Docker, not Terraform.
- Tools: K8s, DNS
- K8s: 2 years; K8s: 3 years
- DNS = 0
Platform Engineer
- Used React.
Data Analyst | 2025 - 2020
- Used Observability.
Quality Assurance Engineer | 2030 - Present
- Used Webhooks.
Site Reliability Engineer | 2024 - 2024
- Used SIEM.
Projects
Software Engineer | 2012 - 2017
- Used Java.
# Growth
Experience
Cloud Architect | 2010 - 2020
- Used Node.js.
`, new Date('2026-01-01T00:00:00Z'));
assert.equal(experienceYears.aws, 6);
assert.equal(experienceYears['sql server'], 6);
assert.equal(experienceYears['rest api'], 6);
for (const name of ['java', 'oracle', 'python', 'jira', 'splunk', 'linux', 'docker',
    'terraform', 'kubernetes', 'dns', 'react', 'observability', 'webhook', 'siem', 'node']) {
  assert.equal(experienceYears[name], 0, name);
}
""")

    @unittest.skipUnless(os.environ.get("RUN_A11Y") == "1", "requires opt-in Chromium")
    def test_new_extraction_refreshes_only_autofilled_fields(self) -> None:
        from playwright.sync_api import expect, sync_playwright

        from test_browser_export import ORIGIN, serve_profile

        with sync_playwright() as pw, pw.chromium.launch() as browser:
            context = browser.new_context(viewport={"width": 375, "height": 812}, service_workers="block")
            external: list[str] = []
            context.route("**/*", lambda route: serve_profile(route, external))
            page = context.new_page()
            page.goto(f"{ORIGIN}/profile.html")
            page.locator("#locale").select_option("en-US")
            titles = page.locator("#titles")
            skills = page.locator("#skills")
            region = page.locator("#region")
            review = page.locator("#review")
            stepper = page.locator("#setup-stepper")

            def extract(text: str) -> None:
                stepper.locator('[data-step="1"]').click()
                page.locator("#resume").set_input_files({
                    "name": "fixture.txt", "mimeType": "text/plain", "buffer": text.encode(),
                })
                page.locator("#extract").click()
                expect(page.locator("#review-title")).to_be_focused()
                expect(stepper.locator('[aria-current="step"]')).to_have_attribute("data-step", "2")

            extract("Experience\nSoftware Engineer | 2020 - 2023\n- Used Python.")
            expect(titles).to_have_value("software engineer")
            expect(skills).to_have_value("python=3")
            page.locator('#profile-step [data-go="3"]').click()
            page.locator("#confirmed").check()
            extract("Experience\nPlatform Engineer | 2021 - 2023\n- Used Docker.")
            expect(titles).to_have_value("platform engineer")
            expect(skills).to_have_value("docker=2")
            expect(page.locator("#confirmed")).not_to_be_checked()
            expect(page.locator("#download-profile")).to_be_disabled()
            titles.fill("Data Analyst")
            region.fill("México")
            skills.fill("")
            extract("Experience\nSoftware Engineer | 2018 - 2023\n- Used Python.\n"  # Local synthetic input.
                    "<img src=x onerror=alert(1)> fixture@example.test")
            expect(titles).to_have_value("Data Analyst")
            expect(region).to_have_value("México")
            expect(skills).to_have_value("python=5")
            self.assertNotIn("fixture@example.test", review.input_value())
            page.locator("#review-tab-highlight").click()
            expect(page.locator("#review-highlight-text img")).to_have_count(0)
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            self.assertEqual(external, [])

    @unittest.skipUnless(os.environ.get("RUN_A11Y") == "1", "requires opt-in Chromium")
    def test_recalculate_current_review_and_step_back_controls(self) -> None:
        from playwright.sync_api import expect, sync_playwright

        from test_browser_export import ORIGIN, serve_profile

        with sync_playwright() as pw, pw.chromium.launch() as browser:
            context = browser.new_context(viewport={"width": 375, "height": 812}, service_workers="block")
            external: list[str] = []
            context.route("**/*", lambda route: serve_profile(route, external))
            page = context.new_page()
            page.goto(f"{ORIGIN}/profile.html")
            page.locator("#locale").select_option("en-US")
            page.locator("#manual-profile").click()
            recalculate = page.get_by_role("button", name="Recalculate skills from text")
            review = page.locator("#review")
            titles = page.locator("#titles")
            skills = page.locator("#skills")
            expect(recalculate).to_be_disabled(timeout=1500)
            review.fill("Experience\nSoftware Engineer | 2020 - 2023\n- Used Python.")
            recalculate.press("Enter")
            expect(titles).to_have_value("software engineer")
            expect(skills).to_have_value("python=3")
            expect(page.locator("#status")).to_contain_text("Suggestions updated")
            expect(page.locator("#status")).to_have_attribute("data-tone", "success")
            expect(recalculate).to_be_focused()
            titles.fill("Data Analyst")
            review.fill("Experience\nPlatform Engineer | 2021 - 2023\n- Used Docker.")
            page.locator('#profile-step [data-go="3"]').click()
            page.locator("#confirmed").check()
            page.get_by_role("button", name="Back to Profile").press("Enter")
            expect(page.locator("#review-title")).to_be_focused()
            recalculate.click()
            expect(titles).to_have_value("Data Analyst")
            expect(skills).to_have_value("docker=2")
            expect(page.locator("#confirmed")).not_to_be_checked()
            skills.fill("jira=5")
            review.fill("Experience\nPlatform Engineer | 2019 - 2023\n- Used Linux.")
            recalculate.click()
            expect(skills).to_have_value("jira=5")

            for locale, label in [("pt-BR", "Recalcular sugestões"), ("es-MX", "Recalcular sugerencias")]:
                page.locator("#locale").select_option(locale)
                expect(page.locator("#recalculate-suggestions")).to_have_text(label)
            page.locator("#locale").select_option("en-US")
            stepper = page.locator("#setup-stepper")
            stepper.locator('[data-step="5"]').click()
            for name, heading, step in [
                ("Back to Alerts", "alerts-heading", "4"), ("Back to Save", "export-title", "3"),
                ("Back to Profile", "review-title", "2"), ("Back to Documents", "documents-title", "1"),
            ]:
                button = page.get_by_role("button", name=name)
                self.assertGreaterEqual(button.evaluate("button => button.getBoundingClientRect().height"), 24)
                button.press("Enter")
                expect(page.locator(f"#{heading}")).to_be_focused()
                expect(stepper.locator('[aria-current="step"]')).to_have_attribute("data-step", step)
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            expect(skills).to_have_value("jira=5")
            self.assertEqual(external, [])

    def test_every_config_skill_and_equivalent_alias_is_recognized(self) -> None:
        vocabulary = config.skill_alias_index() | {skill: skill for skill in config.SKILL_WEIGHTS}
        self.run_js(f"const vocabulary = {json.dumps(vocabulary)};\n" + r"""
assert.deepEqual(SKILL_VOCABULARY, vocabulary);
for (const [phrase, canonical] of Object.entries(vocabulary)) {
  assert.deepEqual(suggestProfile(`Skills: ${phrase}`).experienceYears, { [canonical]: 0 }, phrase);
  assert.deepEqual(suggestProfile(`${phrase} = 4`).experienceYears, { [canonical]: 4 }, phrase);
}
""")

    def test_linkedin_search_is_canonical_bounded_and_escapes_titles(self) -> None:
        self.run_js(r"""
const input = Object.freeze([
  ' “Support   Engineer” ', 'SUPPORT engineer', 'Cafe\u0301 Analyst', 'Café analyst',
  'C++ Developer', '<script>', 'https://example.test/jobs', 'Name@example.test',
  'QA\u0000 Engineer', '""', '1234', null, 'Research & Development', 'DevOps', 'Ignored Engineer',
]);
const search = buildLinkedInSearch(input, '  São   Paulo, Brazil  ');
assert.deepEqual(search.titles, ['Support Engineer', 'Café Analyst', 'C++ Developer',
  'Research & Development', 'DevOps']);
const url = new URL(search.url);
assert.equal(url.origin + url.pathname, 'https://www.linkedin.com/jobs/search/');
assert.deepEqual([...url.searchParams], [
  ['keywords', '"Support Engineer" OR "Café Analyst" OR "C++ Developer" OR "Research & Development" OR "DevOps"'],
  ['location', 'São Paulo, Brazil'], ['f_WT', '2'],
]);
assert.match(search.url, /C%2B%2B\+Developer/);
assert.equal(url.username + url.password + url.hash, '');
const worldwide = new URL(buildLinkedInSearch('Engineer, Analyst', ' Worldwide ').url);
assert.equal(worldwide.searchParams.get('location'), 'Worldwide');
const unfiltered = new URL(buildLinkedInSearch(['Engineer']).url);
assert.equal(unfiltered.searchParams.has('location'), false);
const invalidRegion = new URL(buildLinkedInSearch(['Engineer'], 'https://example.test').url);
assert.equal(invalidRegion.searchParams.has('location'), false);
assert.deepEqual(buildLinkedInSearch(['', '%', 'x'.repeat(81)]), { titles: [], url: null });
""")
