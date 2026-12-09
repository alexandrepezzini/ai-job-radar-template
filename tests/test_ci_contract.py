"""Keep the hosted unit suites isolated without isolating browser loopback."""

import unittest
from pathlib import Path


class CIContractTests(unittest.TestCase):
    def test_unit_suites_use_a_network_namespace(self) -> None:
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/tests.yml").read_text(encoding="utf-8")
        unit_commands = (
            "-B -m unittest discover -s matching_evaluation -v",
            "-m coverage run --source=. --omit='tests/*' -m unittest discover -s tests -v",
        )
        lines = workflow.splitlines()
        for command in unit_commands:
            with self.subTest(command=command):
                matches = [index for index, line in enumerate(lines) if line.rstrip().endswith(command)]
                self.assertEqual(len(matches), 1)
                index = matches[0]
                self.assertGreaterEqual(index, 2)
                self.assertEqual(lines[index - 2].strip(), "run: >-")
                self.assertEqual(
                    lines[index - 1].strip(), 'sudo unshare --net --setuid "$(id -u)" --setgid "$(id -g)" --',
                )
        self.assertIn("run: python -m unittest discover -s tests -p test_a11y.py -v", workflow)
