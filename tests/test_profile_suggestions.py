"""Offline Node tests for the browser profile suggestion and LinkedIn helpers."""

import json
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
`);
assert.deepEqual(result.titles, ['senior support engineer', 'support engineer']);
assert.equal(result.experienceYears.linux, 0);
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

    def test_skill_years_are_explicit_unambiguous_and_never_inferred(self) -> None:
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
  support: 0, aws: 5, 'sql server': 0, 'rest api': 0, python: 0, jira: 0,
  linux: 4, kubernetes: 3, java: 2, api: 11, docker: 0, splunk: 0,
  terraform: 0, security: 0, oracle: 0, node: 0,
});
""")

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
