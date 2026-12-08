import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import ats_registry as registry
import config as cfg
import weekly_audit as audit


REPO = Path(__file__).resolve().parents[1]


def response(data):
    return Mock(status_code=200, **{"json.return_value": data})


class ATSRegistryTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="tmp_rovodev_registry_", dir=REPO)
        self.addCleanup(workspace.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(workspace.name)
        title_config = patch.multiple(cfg, TITLE_KEYWORDS=["support engineer"], EXCLUDE_TITLE_KEYWORDS=["junior"])
        title_config.start()
        self.addCleanup(title_config.stop)

    def test_registration_preserves_config_bytes_and_compilation(self):
        config_copy = Path("config.py")
        shutil.copyfile(REPO / config_copy, config_copy)
        before = config_copy.read_bytes()
        with patch.object(
            audit.mv, "safe_get", return_value=response({"jobs": [{"title": "Senior Support Engineer"}]})
        ):
            added = audit.auto_register_verified_boards({"greenhouse": ["newboard-a", "newboard-b"]})
        self.assertEqual(added, ["greenhouse:newboard-a", "greenhouse:newboard-b"])
        self.assertEqual(config_copy.read_bytes(), before)
        compile(config_copy.read_bytes(), str(config_copy), "exec")
        data = json.loads(registry.REGISTRY_PATH.read_text(encoding="utf-8"))
        self.assertEqual(data, {"greenhouse": ["newboard-a", "newboard-b"], "lever": [], "ashby": []})

    def test_registration_validates_provider_and_slug_and_caps_additions(self):
        added = registry.register_boards(
            {
                "other": ["newboard"],
                "greenhouse": ['bad"slug', "../x", "a", "a" * 64, "board-a", "board-a"],
                "lever": ["board-a", "board-b"],
                "ashby": ["board-c"],
            }
        )
        self.assertEqual(added, ["greenhouse:board-a", "lever:board-a", "lever:board-b"])
        self.assertEqual(
            registry.load_registry(), {"greenhouse": ["board-a"], "lever": ["board-a", "board-b"], "ashby": []}
        )
        with patch.object(registry.os, "replace") as replace:
            self.assertEqual(registry.register_boards({"greenhouse": ["board-a"]}), [])
            replace.assert_not_called()

    def test_atomic_replace_failure_preserves_previous_state(self):
        registry.register_boards({"greenhouse": ["board-a"]})
        before = registry.REGISTRY_PATH.read_bytes()
        with patch.object(registry.os, "replace", side_effect=OSError("failed write")):
            with self.assertRaises(OSError):
                registry.register_boards({"lever": ["board-b"]})
        self.assertEqual(registry.REGISTRY_PATH.read_bytes(), before)
        self.assertEqual(list(registry.REGISTRY_PATH.parent.iterdir()), [registry.REGISTRY_PATH])

    def test_verification_handles_ats_formats_and_title_exclusions(self):
        invalid_json = Mock(status_code=200, **{"json.side_effect": ValueError()})
        replies = [
            invalid_json,
            response({"jobs": [{"title": "Junior Support Engineer"}, {"title": "Sales"}]}),
            response([{"text": "Senior Support Engineer"}]),
            response({"jobs": [{"title": "Support Engineer", "isListed": False}]}),
            response({"jobs": [None, {"title": "Support Engineer", "isListed": True}]}),
        ]
        registry.register_boards({"greenhouse": ["saved-board"]})
        with patch.object(audit.mv, "safe_get", side_effect=replies) as get:
            added = audit.auto_register_verified_boards(
                {
                    "greenhouse": ["atlassian", "saved-board", "../x", "malformed-json", "wrong-titles"],
                    "lever": ["new-lever"],
                    "ashby": ["unlisted-ashby", "new-ashby"],
                }
            )
        self.assertEqual(added, ["lever:new-lever", "ashby:new-ashby"])
        self.assertEqual(get.call_count, len(replies))
        self.assertEqual(
            audit.discover_new_ats_boards(
                [
                    {"url": "https://boards.greenhouse.io/saved-board/jobs/1"},
                    {"url": "https://jobs.lever.co/new-lever/role"},
                ]
            ),
            {},
        )

    def test_verification_stops_at_run_cap_and_skips_without_titles(self):
        found = {"greenhouse": ["board-a", "board-b", "board-c", "board-d"]}
        with patch.object(
            audit.mv, "safe_get", return_value=response({"jobs": [{"title": "Support Engineer"}]})
        ) as get:
            with patch.object(cfg, "TITLE_KEYWORDS", []):
                self.assertEqual(audit.auto_register_verified_boards(found), [])
                get.assert_not_called()
            self.assertEqual(
                audit.auto_register_verified_boards(found),
                ["greenhouse:board-a", "greenhouse:board-b", "greenhouse:board-c"],
            )
            self.assertEqual(get.call_count, 3)

    def test_runtime_profile_rebuilds_effective_lists_without_growing_defaults(self):
        spec = importlib.util.spec_from_file_location("isolated_registry_config", REPO / "config.py")
        if spec is None or spec.loader is None:
            self.fail("Unable to load isolated config module")
        isolated = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(isolated)
        defaults = list(isolated.GREENHOUSE_COMPANIES)
        registry.register_boards({"greenhouse": ["atlassian", "board-a"], "lever": ["board-a"]})
        profile = Path("user_profile.json")
        profile.write_text(json.dumps({"network_connections": {"Network Co": 2}}), encoding="utf-8")
        for _ in range(2):
            isolated.load_runtime_profile()
            self.assertEqual(isolated.GREENHOUSE_COMPANIES, defaults)
            self.assertEqual(isolated.ATS_BOARDS["greenhouse"], defaults + ["board-a", "networkco"])
            self.assertEqual(isolated.ATS_BOARDS["lever"], isolated.LEVER_COMPANIES + ["board-a"])
            self.assertEqual(isolated.NETWORK_CONNECTIONS, {"Network Co": 2})
        profile.unlink()
        self.assertEqual(isolated.load_runtime_profile(), {})
        self.assertEqual(isolated.ATS_BOARDS["greenhouse"], defaults + ["board-a"])
        self.assertEqual(isolated.NETWORK_CONNECTIONS, {})
