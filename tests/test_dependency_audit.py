import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import requests

from scripts import audit_vendored


class DependencyAuditTests(unittest.TestCase):
    def test_inventory_contains_all_vendored_javascript(self) -> None:
        root = Path(__file__).resolve().parents[1]
        entries = audit_vendored.load_inventory(root)
        self.assertEqual({entry.name for entry in entries}, {
            'pdfjs-dist', 'libsodium', 'libsodium-wrappers', 'axe-core',
        })
        self.assertEqual({path for entry in entries for path in entry.files}, {
            path.relative_to(root).as_posix()
            for folder in ('docs/vendor', 'tests/vendor')
            for path in (root / folder).rglob('*')
            if path.suffix in {'.js', '.mjs', '.wasm'}
        })

    def test_audit_uses_exact_versions_and_paginates(self) -> None:
        entry = audit_vendored.Package('example-package', '1.2.3', ())
        with patch.object(audit_vendored, 'query', side_effect=[
            {'vulns': [{'id': 'GHSA-abcd-efgh-ijkl'}], 'next_page_token': 'opaque'},
            {'vulns': [{'id': 'CVE-2025-1234'}, {'id': 'GHSA-abcd-efgh-ijkl'}]},
        ]) as query:
            self.assertEqual(audit_vendored.find_advisories(entry), ['CVE-2025-1234', 'GHSA-abcd-efgh-ijkl'])
        first = {'package': {'ecosystem': 'npm', 'name': entry.name}, 'version': entry.version}
        self.assertEqual(query.call_args_list[0].args, (first,))
        self.assertEqual(query.call_args_list[1].args, ({**first, 'page_token': 'opaque'},))

    def test_malformed_and_repeated_pages_fail_closed(self) -> None:
        entry = audit_vendored.Package('example-package', '1.2.3', ())
        cases: tuple[list[dict[str, object]], ...] = (
            [{'vulns': [{}]}], [{'next_page_token': 'repeat'}] * 2, [{'error': 'outage'}],
        )
        for responses in cases:
            with self.subTest(responses=responses), patch.object(audit_vendored, 'query', side_effect=responses):
                with self.assertRaises(ValueError):
                    audit_vendored.find_advisories(entry)

    def test_exit_codes_distinguish_advisories_and_scan_failure(self) -> None:
        for result, code in (({}, 0), ({'vulns': [{'id': 'CVE-2025-1234'}]}, 1), (requests.Timeout(), 2)):
            with self.subTest(code=code), patch.object(audit_vendored, 'query', side_effect=[result] * 4):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(audit_vendored.main(), code)

    def test_transport_is_scoped_and_rejects_non_success(self) -> None:
        with patch.object(audit_vendored, 'DirectHTTPSClient') as client:
            response = client.return_value.post.return_value
            response.status_code = 429
            with self.assertRaises(ValueError):
                audit_vendored.query({})
            args, kwargs = client.return_value.post.call_args
            self.assertEqual(args, ('https://api.osv.dev/v1/query',))
            self.assertIs(kwargs['allow_redirects'], False)
            policy = client.call_args.kwargs['host_policy']
            self.assertTrue(policy('api.osv.dev'))
            self.assertFalse(policy('other.example'))
