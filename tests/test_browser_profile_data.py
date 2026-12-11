"""Exercise the browser-compatible module with Node in the regular CI job."""

import shutil
import subprocess
import unittest
from pathlib import Path


MODULE_URL = (Path(__file__).resolve().parents[1] / "docs" / "profile-data.mjs").as_uri()


class BrowserProfileDataTests(unittest.TestCase):
    def run_js(self, checks: str) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node.js is required to exercise the browser profile module")
            return
        script = (
            'import assert from "node:assert/strict";\n'
            f'import {{ redactText, makeProfile }} from "{MODULE_URL}";\n' + checks
        )
        # Only the discovered Node binary and hard-coded synthetic test scripts are used, without a shell.
        result = subprocess.run(  # noqa: S603
            [node, "--input-type=module", "-"],
            input=script, capture_output=True, text=True, timeout=10, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_cron_sync_only_changes_a_recognized_job_schedule(self) -> None:
        url = (Path(__file__).resolve().parents[1] / 'docs/github-publication.mjs').as_uri()
        self.run_js(f'import * as github from "{url}";\n' + r'''
const workflow = `name: Job Monitor
on:
  schedule:
    - cron: '17 12 * * *' # run
  workflow_dispatch:
jobs:
  scan: {}
`;
assert.equal(github.updateJobCron(workflow, '4x'), workflow.replace('17 12', '17 0,6,12,18'));
assert.throws(() => github.updateJobCron(workflow.replace('  schedule:', '  push:'), '2x'), /scheduleUnavailable/);
const ambiguous = workflow.replace('  workflow_dispatch:', "    - cron: '0 1 * * *'");
assert.throws(() => github.updateJobCron(ambiguous, '2x'), /scheduleUnavailable/);
''')

    def test_publication_sync_requires_opt_in_and_does_not_move_ref_on_failure(self) -> None:
        url = (Path(__file__).resolve().parents[1] / 'docs/github-publication.mjs').as_uri()
        self.run_js(f'import {{publishProfile}} from "{url}";\n' + r'''
const target = {name: 'user/my-radar', id: 1, branch: 'main'};
const path = '.github/workflows/job_monitor.yml';
const head = 'a'.repeat(40), tree = 'b'.repeat(40), next = 'c'.repeat(40);
for (const mode of ['off', 'success', 'denied', 'invalid', 'public']) {
  const writes = [];
  let downloads = 0;
  let current = head;
  globalThis.fetch = async (url, opts) => {
    const part = url.pathname.replace('/repos/user/my-radar', '');
    const payload = opts.body ? JSON.parse(opts.body) : null;
    if (opts.method !== 'GET') writes.push([part, payload]);
    const ref = () => ({ref: 'refs/heads/main', object: {type: 'commit', sha: current}});
    if (part === '') return Response.json({id: 1, private: mode !== 'public', visibility: 'private',
      full_name: target.name, default_branch: 'main'});
    if (part === '/git/ref/heads/main') return Response.json(ref());
    if (part === `/git/commits/${head}`) return Response.json({sha: head, tree: {sha: tree}});
    if (part === `/contents/${path}`) {
      downloads++;
      assert.equal(url.searchParams.get('ref'), head);
      const source = mode === 'invalid' ? 'on: push\n' : "on:\n  schedule:\n    - cron: '17 12 * * *'\n";
      return Response.json({type: 'file', path, encoding: 'base64', content: btoa(source)});
    }
    if (part === '/git/trees') return Response.json({sha: tree}, {status: mode === 'denied' ? 403 : 201});
    if (part === '/git/commits') return Response.json({sha: next}, {status: 201});
    if (part === '/git/refs/heads/main') { current = next; return Response.json(ref()); }
    assert.fail(`Unexpected request: ${part}`);
  };
  const publication = publishProfile(target, 'fixture', '{}', 'synthetic', mode === 'off' ? null : '4x');
  if (mode === 'off' || mode === 'success') {
    assert.equal(await publication, next);
    assert.equal(writes[0][1].tree.length, mode === 'off' ? 2 : 3);
    if (mode === 'success') assert.match(writes[0][1].tree[2].content, /17 0,6,12,18/);
  } else {
    await assert.rejects(publication);
    assert.equal(writes.length, mode === 'denied' ? 1 : 0);
    assert.equal(current, head);
  }
  assert.equal(downloads, ['off', 'public'].includes(mode) ? 0 : 1);
}
''')

    def test_connections_csv_keeps_only_safe_top_company_counts(self) -> None:
        self.run_js(f'import * as data from "{MODULE_URL}";\n' + r'''
const base = '\uFEFFNotes:\r\nThe names are never kept.\r\n\r\nFirst Name,Last Name,Email Address,Company,Position\r\n';
const rows = 'Sample,Person,fixture@example.test,"Widgets, ""Quoted""\r\nInc.",Engineer\r\n' +
  'Sample,Person,fixture@example.test,"Widgets, ""Quoted"" Inc.",Engineer\r\n' +
  'Sample,Person,fixture@example.test,Sample Person,Engineer\r\n' +
  'Sample,Person,fixture@example.test,fixture@example.test,Engineer\r\n' +
  'Sample,Person,fixture@example.test,__proto__,Engineer\r\n';
const csv = base + rows + Array.from({length: 151}, (_, i) => `,, ,Company ${i},\r\n`).join('');
const counts = data.parseConnectionsCsv(csv);
assert.equal(Object.keys(counts).length, 150);
assert.equal(counts['Widgets, "Quoted" Inc.'], 2);
assert.equal(counts['Company 148'], 1);
for (const value of ['Sample', 'Person', 'example.test', '__proto__', 'Company 149']) {
  assert.ok(!JSON.stringify(counts).includes(value));
}
assert.deepEqual(data.parseConnectionsCsv(base), {});
for (const invalid of ['Company\nFoo', base + 'a,b,c,"unterminated', base + 'a,b,c,"Bad"tail,',
  base + 'a,b,c,bad"quote,', base + 'a,b,c,Different,Engineer,Extra', base + '\0']) {
  assert.throws(() => data.parseConnectionsCsv(invalid), /connectionsInvalid/);
}
assert.throws(() => data.parseConnectionsCsv('é'.repeat(5 * 1024 * 1024 + 1)), /connectionsSize/);
let reads = 0;
await assert.rejects(() => data.readConnectionsFile({name: 'Connections.csv', size: 10 * 1024 * 1024 + 1,
  arrayBuffer: async () => { reads++; }}), /connectionsSize/);
await assert.rejects(() => data.readConnectionsFile({name: 'Connections.txt', size: 1,
  arrayBuffer: async () => { reads++; }}), /connectionsInvalid/);
assert.equal(reads, 0);
const encoded = new TextEncoder().encode(base + rows);
assert.deepEqual(await data.readConnectionsFile({name: 'Connections.CSV', size: encoded.length,
  arrayBuffer: async () => encoded.buffer}), {'Widgets, "Quoted" Inc.': 2});
await assert.rejects(() => data.readConnectionsFile({name: 'Connections.csv', size: 1,
  arrayBuffer: async () => new Uint8Array([255]).buffer}), /connectionsInvalid/);
''')

    def test_validates_advanced_profile_fields(self) -> None:
        self.run_js(r'''
for (const [field, values] of Object.entries({careerPreset: ['bogus', null], minFitPercent: [9, 96, 41.5, '40'],
  maxJobAgeDays: [0, 91], minSalaryBrl: [-1, 0.1], minSalaryUsd: [Infinity, Number.MAX_SAFE_INTEGER + 1],
  startHour: [-1, 24], endHour: [-1, 24], seniorOnly: [null, 1, 'true'],
  networkConnections: [[], null, {'Example': 0}, {'Example': '2'}, {'someone@example.test': 1}]})) {
  for (const value of values) assert.throws(() => makeProfile({[field]: value}));
}
assert.deepEqual(makeProfile({startHour: 22, endHour: 6, seniorOnly: false}).senior_only, false);
''')

    def test_redacts_offline_address_patterns_and_disguised_contacts(self) -> None:
        self.run_js(r'''
const source = ["Email: ｆｉｘｔｕｒｅ＠ｅｘａｍｐｌｅ．ｔｅｓｔ", "user\u200b@example.test", "RG: SP-12.345.678 X",
  "Rua Exemplo 42, 12345-678", "C. P. 12345", "Calle Ficticia 23\n98765-432", "DOB # 01 de enero de 2001",
  "Road map", "Piso salarial", "BRL 120000000", "May 2023 - Present"].join("\n");
const clean = redactText(source);
const privateDetails = ["example.test", "12.345.678 X", "Exemplo 42", "12345-678", "12345", "Ficticia 23",
  "98765-432", "enero de 2001"];
for (const raw of privateDetails) assert.ok(!clean.includes(raw), `unredacted fixture: ${raw}`);
for (const text of ["Road map", "Piso salarial", "BRL 120000000", "May 2023 - Present"]) {
  assert.ok(clean.includes(text));
}
''')

    def test_redacts_linkedin_candidate_line_and_repeated_name(self) -> None:
        self.run_js(r'''
const text = ['Contact', 'Top skills', 'Project Management', 'Summary', 'Álvaro de Souza',
  'Support Engineer', 'alvaro presented a roadmap. Worked with A\u0301lvaro de Souza.'].join('\n');
const clean = redactText(text);
assert.ok(!/álvaro|alvaro|souza/iu.test(clean));
assert.ok(clean.includes('[CANDIDATE_NAME_REMOVED]'));
assert.ok(clean.includes('Project Management'));
assert.ok(clean.includes('Support Engineer'));
assert.equal(redactText(clean), clean);
''')

    def test_schedule_is_preserved_in_profile(self) -> None:
        self.run_js('''
const profile = makeProfile({schedule: '4x', utcOffset: 5.75});
assert.equal(profile.frequency, '4x');
assert.equal(profile.schedule, '4x');
assert.equal(profile.utc_offset, 5.75);
assert.throws(() => makeProfile({schedule: 'weekly'}), RangeError);
assert.throws(() => makeProfile({utcOffset: 14.25}), RangeError);
''')

    def test_repository_url_is_parsed_without_accepting_other_destinations(self) -> None:
        url = (Path(__file__).resolve().parents[1] / 'docs/github-publication.mjs').as_uri()
        self.run_js(f'import {{repositoryName}} from "{url}";\n' + '''
for (const value of ['user/my-radar', 'https://github.com/user/my-radar.git/']) {
  assert.equal(repositoryName(value), 'user/my-radar');
}
for (const value of ['https://github.com', 'https://github.com.evil.test/user/repo',
  'https://github.com/user/repo?x=1', 'https://github.com/user/../repo',
  'https://github.com/AlexandrePezzini/AI-Job-Radar-Template.git']) {
  assert.throws(() => repositoryName(value), /invalidRepo/);
}
''')

    def test_redacts_urls_contact_details_and_identifiers(self) -> None:
        self.run_js(r"""
const raw = [
  "Name: Sample Person",
  "Email: user+radar@example.test; Phone: +55 (83) 91234-5678",
  "Phone: 555.010.1234; mailto:alias@example.test; tel:+15550101234",
  "[Portfolio](https://sample.example.test/path?email=alias@example.test&ref=example)",
  "linkedin.com/in/example-ID?ref=example; github.com/example-ID; www.example.test/path",
  "CPF: 12345678909; 123.456.789-09; CNPJ: 12345678000199; SSN: 123-45-6789",
  "RG: 12.345.678-9; CURP: ABCD010101HABCDE00; RFC: ABC010101ABC",
  "Address: 12 Example Street\nDate of birth: 2001-01-01",
  "Support Engineer | Kubernetes, C++, .NET, RGBA, RFC process | 2019-2024 | USD 120000000",
].join("\n");
const clean = redactText(raw);
for (const removed of ["Sample Person", "@example.test", "91234-5678", "555.010.1234", "+15550101234",
  "sample.example.test", "ref=example", "example-ID", "www.example.test", "12345678909", "123.456.789-09",
  "12345678000199", "123-45-6789", "12.345.678-9", "ABCD010101HABCDE00", "ABC010101ABC", "12 Example Street",
  "2001-01-01"]) {
  assert.ok(!clean.includes(removed), `unredacted fixture: ${removed}`);
}
assert.match(clean, /\[EMAIL_REMOVED\]/);
assert.match(clean, /\[URL_REMOVED\]/);
assert.equal(clean.split("\n").at(-1), raw.split("\n").at(-1));
assert.equal(redactText(clean), clean);
assert.equal(redactText(""), "");
""")

    def test_preserves_linkedin_role_dates_without_exposing_contacts_or_birth_dates(self) -> None:
        self.run_js(r"""
const dates = [
  "May 2023 - Present (3 years 8 months)",
  "maio de 2023 – o momento · 3 anos e 8 meses",
  "may. de 2023 hasta la actualidad (3 años y 8 meses)",
  "05/2023 - 12/2026",
];
const source = [...dates, "Phone: 212-555-0182", "Tel: 05-2023-2026",
  "Fecha de nacimiento: 05/2023 - 12/2026"].join("\n");
assert.equal(redactText(source), [...dates, "Phone: [PHONE_REMOVED]", "Tel: [PHONE_REMOVED]",
  "Fecha de nacimiento: [DOB_REMOVED]"].join("\n"));
""")

    def test_cleans_atlassian_export_metadata_and_only_pdf_blank_lines(self) -> None:
        self.run_js(f'import * as data from "{MODULE_URL}";\n' + r'''
const footer = "Exported from 00000000-0000-4000-8000-000000000001 " +
  "by 123456:00000000-0000-4000-8000-000000000002 on 2026-12-10 16:02:14.123456 UTC";
const source = ["Support Engineer", "", footer, "exported_from_atlassian_cloud", "Jira=3",
  "Exported from a previous role by a teammate on Friday", "Keep exported_from_atlassian_cloud_extra",
  "Email: fixture@example.test"].join("\r\n");
const expected = ["Support Engineer", "", "Jira=3", "Exported from a previous role by a teammate on Friday",
  "Keep exported_from_atlassian_cloud_extra", "Email: [EMAIL_REMOVED]"].join("\n");
assert.deepEqual(data.prepareReviewText(source, false, 60000), {text: expected, metadataRemoved: 2});
assert.deepEqual(data.prepareReviewText(source, true, 60000),
  {text: expected.replace("\n\n", "\n"), metadataRemoved: 2});
assert.deepEqual(data.prepareReviewText(`${footer} exported_from_atlassian_cloud`, true, 60000),
  {text: "", metadataRemoved: 2});
assert.deepEqual(data.prepareReviewText(footer.replace(" by ", "\nby ").replace(" on ", "\non "), true, 20),
  {text: "", metadataRemoved: 1});
assert.deepEqual(data.prepareReviewText(`A\n${footer}\nB`, false, 3), {text: "A\nB", metadataRemoved: 1});
assert.equal(data.redactText(footer), "");
assert.equal(data.prepareReviewText("# Role\n\n- Jira", false, 60000).text, "# Role\n\n- Jira");
assert.deepEqual(Array.from(data.redactionMarkers("[EMAIL_REMOVED] [PHONE_REMOVED] [OTHER_REMOVED]"), m => m[0]),
  ["[EMAIL_REMOVED]", "[PHONE_REMOVED]"]);
''')

    def test_returns_only_wire_profile_fields_with_monitor_defaults(self) -> None:
        self.run_js(r"""
const profile = makeProfile({
  titles: " Support   Engineer, ,Cloud Support, SUPPORT Engineer ",
  region: " Brazil ", language: "pt-BR", skills: " Linux = 3\r\n\r\nC++=0\nNode.js = 2 ", channel: "email",
  gemini_opt_in: true, github_pat: "unused synthetic field", resume: "not a profile field",
});
assert.deepEqual(JSON.parse(JSON.stringify(profile)), {
  target_titles: ["support engineer", "cloud support"], target_region: "Brazil",
  career_preset: "auto_resume", experience_years: { linux: 3, "c++": 0, "node.js": 2 },
  notification_channel: "email", language: "pt-BR", gemini_opt_in: false,
  frequency: "1x", schedule: "1x", min_fit_percent: 40, min_salary_brl: 0, min_salary_usd: 0,
  max_job_age_days: 30, utc_offset: -3, start_hour: 6, end_hour: 22, senior_only: true, network_connections: {},
});
const defaults = makeProfile({ titles: "", region: " " });
assert.deepEqual(defaults.target_titles, []);
assert.deepEqual(defaults.experience_years, {});
assert.equal(defaults.target_region, "Worldwide");
assert.equal(defaults.language, "en-US");
assert.equal(defaults.utc_offset, -5);
assert.equal(defaults.notification_channel, "telegram");
assert.equal(makeProfile({language: "es-MX"}).utc_offset, -6);
""")

    def test_rejects_malformed_duplicate_and_reserved_skills(self) -> None:
        self.run_js(r"""
for (const skills of [
  "Linux", "=4", "Linux=", "Linux=-2", "Linux=1.5", "Linux=3e1", "Linux=0x5", "Linux=2=3",
  "Linux=9007199254740992", "Linux=2\n linux =3", "Cafe\u0301=2\nCafé=3", "__proto__=3",
  "constructor=2", "prototype=2",
]) {
  assert.throws(() => makeProfile({skills}), error =>
    error instanceof RangeError && !error.message.includes(skills), skills);
}
assert.throws(() => makeProfile({skills: []}), TypeError);
assert.throws(() => makeProfile({language: "unknown"}), RangeError);
assert.throws(() => makeProfile({channel: "unknown"}), RangeError);
""")
