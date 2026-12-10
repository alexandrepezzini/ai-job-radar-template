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
  terraform: 0, security: 0, oracle: 0, node: 0,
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

            def extract(text: str) -> None:
                page.locator("#resume").set_input_files({
                    "name": "fixture.txt", "mimeType": "text/plain", "buffer": text.encode(),
                })
                page.locator("#extract").click()
                expect(page.locator("#documents-badge")).to_be_visible()

            extract("Experience\nSoftware Engineer | 2020 - 2023\n- Used Python.")
            expect(titles).to_have_value("software engineer")
            expect(skills).to_have_value("python=3")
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
