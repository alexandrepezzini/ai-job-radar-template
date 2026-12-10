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

    def test_returns_only_wire_profile_fields_with_monitor_defaults(self) -> None:
        self.run_js(r"""
const profile = makeProfile({
  titles: " Support   Engineer, ,Cloud Support, SUPPORT Engineer ",
  region: " Brazil ", language: "pt-BR", skills: " Linux = 3\r\n\r\nC++=0\nNode.js = 2 ", channel: "email",
  gemini_opt_in: true, github_pat: "unused synthetic field", resume: "not a profile field",
});
assert.deepEqual(JSON.parse(JSON.stringify(profile)), {
  target_titles: ["support engineer", "cloud support"], target_region: "Brazil",
  career_preset: "general_remote", experience_years: { linux: 3, "c++": 0, "node.js": 2 },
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
