import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
MERGE = SCRIPTS / "merge_seen_jobs.py"
TOKEN = "mock-token-not-a-credential"
REMOTE = "https://github.com/example/radar.git"
REF = "refs/heads/release/radar"
A, B, C = (char * 64 for char in "abc")


FROZEN_PYTHON = """
import datetime
import os
import runpy
import sys

class FrozenDateTime(datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        instant = cls(2026, 12, 8, 12, tzinfo=datetime.UTC)
        return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

if sys.argv[1] == "-":  # Let the shell wrapper validate its event normally.
    os.execv(sys.executable, [sys.executable, *sys.argv[1:]])
if sys.argv[1] == "-c":  # Replace the GitHub privacy API with a synthetic outcome.
    import json
    from pathlib import Path
    assert "enforce_private_actions_guard()" in sys.argv[2]
    assert os.environ.get("GITHUB_TOKEN")
    control = json.loads((Path(os.environ["FIXTURE"]) / "control").read_text())
    sys.exit(0 if control.get("verified_private") else 2)
if sys.argv[1:3] == ["-m", "matches_export"]:
    from pathlib import Path
    validator = str(Path(os.environ["FIXTURE"]).parent.parent / "matches_export.py")
    sys.path.insert(0, str(Path(validator).parent))
    sys.argv = [validator, *sys.argv[3:]]
    runpy.run_path(validator, run_name="__main__")
    sys.exit(0)
datetime.datetime = FrozenDateTime
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def job(title, ts="2026-12-01T10:00:00+00:00"):
    return {"company": "Example", "title": title, "ts": ts, "first_seen": "2026-12-01T10:00:00Z"}


# No Git executable is reached. The shim simulates tree/blob lookup, a temporary
# index and successive upstream snapshots, recording only non-secret arguments.
FAKE_GIT = r"""
import base64
import hashlib
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
root = Path(os.environ["FIXTURE"])
control = json.loads((root / "control").read_text())
index = Path(os.environ.get("GIT_INDEX_FILE", "/invalid-test-index"))
log = root / "git.jsonl"
prev = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
fetches = sum("fetch" in call for call in prev)
with log.open("a") as out:
    out.write(json.dumps(args) + "\n")
if "GH_TOKEN" in os.environ or "GITHUB_TOKEN" in os.environ or "GIT_TRACE_CURL" in os.environ:
    sys.exit(98)
remote = "https://github.com/example/radar.git"
ref = "refs/heads/release/radar"
if "push" in args or "fetch" in args:
    expected = "Authorization: Basic " + base64.b64encode(b"x-access-token:mock-token-not-a-credential").decode()
    assert os.environ.get("RADAR_STATE_AUTH") == expected
    assert f"--config-env=http.{remote}.extraHeader=RADAR_STATE_AUTH" in args
    assert "http.followRedirects=false" in args
    assert expected not in " ".join(args)
    if "fetch" in args:
        assert args[-2:] == [remote, ref]
        if control.get("fetch_error"):
            print("simulated secret-bearing diagnostics: mock-token-not-a-credential", file=sys.stderr)
            sys.exit(1)
    else:
        assert args[-2:] == [remote, f"commit:{ref}"]
        if fetches <= control.get("rejections", 0):
            sys.exit(1)
    sys.exit(0)
assert "RADAR_STATE_AUTH" not in os.environ

cmd = args[0]
if cmd == "check-ref-format":
    sys.exit(0 if args[1] == ref else 1)
if cmd == "ls-remote":
    assert args == ["ls-remote", "--get-url", remote]
    print(control.get("rewrite", remote))
elif cmd == "config":
    assert args[1:] == ["--get-regexp", r"^url\..*\.pushinsteadof$"]
    sys.exit(0 if control.get("push_rewrite") else 1)
elif cmd == "rev-parse":
    refs = {"--show-prefix": "", "HEAD": "base", "FETCH_HEAD^{commit}": f"tip{fetches}",
            f"tip{fetches}^{{tree}}": "original-tree"}
    print(refs[args[-1]])
elif cmd == "ls-tree":
    path = root / args[1] / args[-1]
    if path.is_symlink():
        print(f"120000 blob {'a' * 40}\t{args[-1]}")
    elif path.is_dir():
        print(f"040000 tree {'a' * 40}\t{args[-1]}")
    elif path.is_file():
        oid = hashlib.sha1(path.read_bytes()).hexdigest()
        (root / oid).write_bytes(path.read_bytes())
        print(f"100644 blob {oid}\t{args[-1]}")
elif cmd == "cat-file":
    sys.stdout.buffer.write((root / args[-1]).read_bytes())
elif cmd == "read-tree":
    index.write_text("")
elif cmd == "hash-object":
    contents = Path(args[-1]).read_bytes()
    oid = hashlib.sha1(contents).hexdigest()
    if "-w" in args:
        (root / oid).write_bytes(contents)
    print(oid)
elif cmd == "update-index":
    _, oid, path = args[-1].split(",")
    with index.open("a") as out:
        out.write(path + "\n")
    target = root / f"candidate{fetches}" / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes((root / oid).read_bytes())
elif cmd == "write-tree":
    print("changed-tree" if index.read_text() else "original-tree")
elif "commit-tree" in args:
    assert args[-3:] == [f"tip{fetches}", "-m", "test state [skip ci]"]
    print("commit")
else:
    raise AssertionError(args)
"""


class MergeSeenJobsTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="tmp_rovodev_", dir=Path.cwd())
        self.addCleanup(temp.cleanup)
        self.local, self.remote = (Path(temp.name) / name for name in ("local", "remote"))

    def merge(self):
        # Execute the checked-in Python script with temporary fixture paths.
        return subprocess.run(  # noqa: S603
            [sys.executable, "-B", "-c", FROZEN_PYTHON, str(MERGE), str(self.local), str(self.remote)],
            capture_output=True,
            check=False,
        )

    def test_merge_uses_temporal_order_preserves_unique_entries_and_offset(self):
        local = {A: job("newer", "2026-12-01T09:00:00-03:00"), B: job("local"), "_tg_offset": 7}
        remote = {A: job("older"), C: job("remote"), "_tg_offset": 9}
        self.local.write_text(json.dumps(local))
        self.remote.write_text(json.dumps(remote))
        self.assertEqual(self.merge().returncode, 0)
        self.assertEqual(json.loads(self.remote.read_text()), {**remote, A: local[A], B: local[B]})

    def test_equal_or_older_local_entries_leave_destination_bytes_intact(self):
        older = job("older", "2026-12-01T08:00:00+00:00")
        self.local.write_text(json.dumps({A: older, B: job("equal but different")}))
        remote = json.dumps({A: job("newer"), B: job("equal")}, indent=4)
        self.remote.write_text(remote)
        self.assertEqual(self.merge().returncode, 0)
        self.assertEqual(self.remote.read_text(), remote)

    def test_merge_keeps_earliest_live_first_seen_and_migrates_legacy_entries(self):
        earlier = "2026-11-25T05:00:00-03:00"
        local = {A: {**job("older"), "first_seen": earlier}}
        remote = {A: job("newer", "2026-12-01T12:00:00Z"), B: {"company": "Example", "title": "legacy"}}
        remote[B]["ts"] = "2025-01-01T00:00:00Z"
        self.local.write_text(json.dumps(local))
        self.remote.write_text(json.dumps(remote))

        self.assertEqual(self.merge().returncode, 0)
        self.assertEqual(json.loads(self.remote.read_text()), {
            A: {**remote[A], "first_seen": earlier}, B: {**remote[B], "first_seen": "2026-12-08T12:00:00+00:00"},
        })

    def test_merge_keeps_fresh_sighting_of_expired_hash(self):
        fresh = job("concurrent")
        stale = {**job("stale", "2026-12-01T12:00:00Z"), "first_seen": "2026-09-01T00:00:00Z"}
        self.local.write_text(json.dumps({A: stale, B: stale}))
        self.remote.write_text(json.dumps({A: fresh}))

        self.assertEqual(self.merge().returncode, 0)
        self.assertEqual(json.loads(self.remote.read_text()), {A: fresh})

    def test_invalid_inputs_fail_closed_without_logging_values(self):
        invalid = [
            "{oops_private_value",
            "[]",
            '{"_tg_offset":NaN}',
            '{"_tg_offset": true}',
            '{"_tg_offset":1,"_tg_offset":2}',
            '{"wrong-key":{}}',
            json.dumps({A: job("private", "2026-12-01T10:00:00")}),
            json.dumps({A: job("private", "not-a-date")}),
            json.dumps({A: {**job("private"), "first_seen": "2026-12-01T10:00:00"}}),
            json.dumps({A: {**job("private"), "first_seen": None}}),
        ]
        for malformed in invalid:
            for left, right in ((malformed, "{}"), ("{}", malformed)):
                with self.subTest(malformed=malformed, side=(left == malformed)):
                    self.local.write_text(left)
                    self.remote.write_text(right)
                    result = self.merge()
                    self.assertNotEqual(result.returncode, 0)
                    self.assertNotIn(b"private", result.stderr)
                    self.assertEqual(self.remote.read_text(), right)


class CommitStateTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="tmp_rovodev_", dir=Path.cwd())
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.checkout = self.root / "checkout"
        self.checkout.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.fixture = self.root / "fixture"
        self.fixture.mkdir()
        self.tmp = self.root / "scratch"
        self.tmp.mkdir()
        self.event = self.root / "event.json"
        self.event.write_text(
            json.dumps({"repository": {"full_name": "example/radar", "default_branch": "release/radar"}})
        )
        self.install_mock("git", f"#!{sys.executable}\n{FAKE_GIT}")
        self.install_mock("sleep", "#!/bin/sh\nexit 0\n")
        self.install_mock("python", f"#!{sys.executable} -B\n{FROZEN_PYTHON}")
        self.env = {
            "PATH": f"{self.bin}{os.pathsep}{os.defpath}",
            "FIXTURE": str(self.fixture),
            "TMPDIR": str(self.tmp),
            "GITHUB_ACTIONS": "true",
            "GH_TOKEN": TOKEN,
            "GITHUB_REPOSITORY": "example/radar",
            "GITHUB_EVENT_PATH": str(self.event),
            "GITHUB_REF": REF,
            "GITHUB_REF_NAME": "release/radar",
            "GIT_TRACE_CURL": "1",
        }

    def install_mock(self, name, contents):
        path = self.bin / name
        path.write_text(contents)
        path.chmod(0o700)

    def write(self, snapshot, path, value):
        dest = self.checkout / path if snapshot == "local" else self.fixture / snapshot / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(value) if not isinstance(value, str) else value)

    def calls(self):
        log = self.fixture / "git.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def run_script(self, *paths, **control):
        (self.fixture / "control").write_text(json.dumps(control))
        # Execute the checked-in wrapper against the temporary checkout and mock Git.
        result = subprocess.run(  # noqa: S603
            [str(SCRIPTS / "commit_state.sh"), "test state", *paths],
            cwd=self.checkout,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertNotIn(TOKEN, result.stdout + result.stderr + repr(self.calls()))
        self.assertEqual(list(self.tmp.iterdir()), [])
        return result

    def test_retries_merge_against_latest_default_branch(self):
        self.write("local", "seen_jobs.json", {A: job("local")})
        self.write("tip1", "seen_jobs.json", {B: job("upstream first")})
        self.write("tip2", "seen_jobs.json", {C: job("upstream latest")})
        self.write("local", "unrelated.txt", "untouched")
        result = self.run_script("seen_jobs.json", rejections=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sum("fetch" in call for call in self.calls()), 2)
        self.assertEqual(sum("push" in call for call in self.calls()), 2)
        self.assertEqual(
            json.loads((self.fixture / "candidate2/seen_jobs.json").read_text()),
            {A: job("local"), C: job("upstream latest")},
        )
        self.assertEqual((self.checkout / "unrelated.txt").read_text(), "untouched")
        self.assertEqual(json.loads((self.checkout / "seen_jobs.json").read_text()), {A: job("local")})

    def test_retry_does_not_restore_expired_job_and_keeps_new_upstream_job(self):
        path = "seen_jobs.json"
        expired = {**job("expired"), "first_seen": "2026-09-01T10:00:00Z"}
        fresh = {**job("concurrent"), "first_seen": "2026-12-01T10:00:00Z"}
        self.write("base", path, {A: expired})
        self.write("local", path, {})
        self.write("tip1", path, {A: expired})
        self.write("tip2", path, {A: expired, B: fresh})

        result = self.run_script(path, rejections=1)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads((self.fixture / "candidate1" / path).read_text()), {})
        self.assertEqual(json.loads((self.fixture / "candidate2" / path).read_text()), {B: fresh})

    def test_only_changed_allowlisted_paths_are_added(self):
        report = "weekly_audit_report.md"
        registry = "state/ats_registry.json"
        self.write("local", report, "report")
        self.write("local", registry, {"lever": ["example"]})
        self.write("base", registry, {"lever": ["example"]})
        result = self.run_script(report, registry, "state/pending_roles.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list((self.fixture / "candidate1").iterdir()), [self.fixture / "candidate1" / report])

    def test_unchanged_or_absent_state_never_contacts_remote(self):
        self.write("local", "user_profile.json", {})
        self.write("base", "user_profile.json", {})
        self.assertEqual(self.run_script("user_profile.json", "seen_jobs.json").returncode, 0)
        self.assertFalse(any("fetch" in call for call in self.calls()))

    def test_invalid_or_duplicate_paths_are_rejected_before_git(self):
        for paths in (
            (".github/workflows/job_monitor.yml",),
            ("state/../seen_jobs.json",),
            ("state/*",),
            ("-A",),
            ("seen_jobs.json", "seen_jobs.json"),
        ):
            with self.subTest(paths=paths):
                self.assertNotEqual(self.run_script(*paths).returncode, 0)
                self.assertEqual(self.calls(), [])

    def test_private_export_requires_private_event_and_live_verification(self):
        path = "data/latest_matches.json"
        self.write("local", path, {"schema_version": 1, "generated_at": "2026-12-10T12:00:00Z", "matches": []})
        for private, verified in ((False, False), (True, False), (True, True)):
            with self.subTest(private=private, verified=verified):
                self.event.write_text(json.dumps({"repository": {
                    "full_name": "example/radar", "default_branch": "release/radar", "private": private,
                }}))
                result = self.run_script(path, verified_private=verified)
                self.assertEqual(result.returncode == 0, private and verified, result.stderr)
                if not verified:
                    self.assertEqual(self.calls(), [])

    def test_feature_branch_and_mismatched_event_repository_are_rejected(self):
        self.env["GITHUB_REF"] = "refs/heads/something-else"
        self.assertNotEqual(self.run_script("seen_jobs.json").returncode, 0)
        self.env["GITHUB_REF"] = REF
        self.env["GITHUB_REPOSITORY"] = "example/other"
        self.assertNotEqual(self.run_script("seen_jobs.json").returncode, 0)
        self.assertEqual(self.calls(), [])

    def test_rewritten_remote_is_rejected(self):
        self.assertNotEqual(self.run_script("seen_jobs.json", rewrite="https://wrong.invalid/radar").returncode, 0)
        self.assertFalse(any("fetch" in call for call in self.calls()))

    def test_push_only_url_rewrite_is_rejected(self):
        self.assertNotEqual(self.run_script("seen_jobs.json", push_rewrite=True).returncode, 0)
        self.assertFalse(any("fetch" in call for call in self.calls()))

    def test_upstream_symlink_is_rejected(self):
        self.write("local", "seen_jobs.json", {})
        tip = self.fixture / "tip1"
        tip.mkdir()
        (tip / "seen_jobs.json").symlink_to(self.event)
        self.assertNotEqual(self.run_script("seen_jobs.json").returncode, 0)
        self.assertFalse(any("push" in call for call in self.calls()))

    def test_upstream_already_supersedes_local_seen_jobs(self):
        self.write("local", "seen_jobs.json", {A: job("local")})
        self.write("tip1", "seen_jobs.json", {A: job("upstream", "2026-12-01T11:00:00+00:00")})
        result = self.run_script("seen_jobs.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(any("fetch" in call for call in self.calls()))
        self.assertFalse(any("push" in call for call in self.calls()))

    def test_local_symlink_parent_is_rejected(self):
        (self.checkout / "state").symlink_to(self.fixture, target_is_directory=True)
        self.assertNotEqual(self.run_script("state/ats_registry.json").returncode, 0)
        self.assertFalse(any("fetch" in call for call in self.calls()))

    def test_invalid_local_or_upstream_json_blocks_push(self):
        self.write("local", "seen_jobs.json", "[]")
        self.assertNotEqual(self.run_script("seen_jobs.json").returncode, 0)
        self.assertFalse(any("fetch" in call for call in self.calls()))
        self.write("local", "seen_jobs.json", {A: job("local")})
        self.write("tip1", "seen_jobs.json", "[]")
        self.assertNotEqual(self.run_script("seen_jobs.json").returncode, 0)
        self.assertFalse(any("push" in call for call in self.calls()))

    def test_nonmergeable_upstream_edit_is_not_overwritten(self):
        path = "user_profile.json"
        self.write("base", path, {"v": 1})
        self.write("local", path, {"v": 2})
        self.write("tip1", path, {"v": 3})
        result = self.run_script(path)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("State changed upstream", result.stderr)
        self.assertFalse(any("push" in call for call in self.calls()))

    def test_fetch_failure_is_nonzero_and_transport_diagnostics_are_hidden(self):
        self.write("local", "seen_jobs.json", {})
        result = self.run_script("seen_jobs.json", fetch_error=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("diagnostics", result.stderr)
        self.assertFalse(any("push" in call for call in self.calls()))

    def test_persistent_push_failure_is_nonzero_and_bounded(self):
        self.write("local", "seen_jobs.json", {})
        result = self.run_script("seen_jobs.json", rejections=3)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(sum("push" in call for call in self.calls()), 3)
