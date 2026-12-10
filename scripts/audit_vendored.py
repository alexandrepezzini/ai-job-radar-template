"""Check exact versions of locally vendored npm packages against OSV."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

import requests

from outbound_https import DirectHTTPSClient, https_target

ROOT = Path(__file__).resolve().parents[1]
OSV_URL = 'https://api.osv.dev/v1/query'
MAX_PAGES = 10
PACKAGE_NAME = re.compile(r'(?:@[a-z0-9._-]+/)?[a-z0-9][a-z0-9._-]*')
VERSION = re.compile(r'\d+\.\d+\.\d+(?:-[a-zA-Z0-9.-]+)?(?:\+[a-zA-Z0-9.-]+)?')
ADVISORY_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}')


@dataclass(frozen=True)
class Package:
    name: str
    version: str
    files: tuple[str, ...]


def load_inventory(root: Path) -> list[Package]:
    raw: object = json.loads((root / 'scripts/vendored_dependencies.json').read_text(encoding='utf-8'))
    if not isinstance(raw, list) or not raw:
        raise ValueError('Missing vendored inventory')
    paths = {
        path.relative_to(root).as_posix()
        for folder in ('docs/vendor', 'tests/vendor')
        for path in (root / folder).rglob('*')
        if path.is_file() and path.suffix in {'.js', '.mjs', '.wasm'}
    }
    seen: set[str] = set()
    names: set[str] = set()
    result: list[Package] = []
    for row in raw:
        if not isinstance(row, dict):
            raise ValueError('Invalid inventory entry')
        name, version, files = row.get('name'), row.get('version'), row.get('files')
        if not isinstance(name, str) or not PACKAGE_NAME.fullmatch(name) or name in names:
            raise ValueError('Invalid or duplicate package name')
        if not isinstance(version, str) or not VERSION.fullmatch(version):
            raise ValueError('Expected an exact npm version')
        if not isinstance(files, list) or not files:
            raise ValueError('Missing vendor paths')
        validated: list[str] = []
        for path in files:
            if not isinstance(path, str) or path not in paths or path in seen:
                raise ValueError('Invalid, missing or duplicate vendor path')
            validated.append(path)
            seen.add(path)
        names.add(name)
        result.append(Package(name, version, tuple(validated)))
    if seen != paths:
        raise ValueError('Untracked vendored assets in inventory')
    return result


def osv_host(host: str) -> bool:
    return host == 'api.osv.dev'


def query(payload: dict[str, object]) -> object:
    url, _, _ = https_target(OSV_URL, osv_host)
    response = DirectHTTPSClient(host_policy=osv_host).post(url, json=payload, timeout=15, allow_redirects=False)
    if response.status_code != 200:
        raise ValueError('OSV did not return HTTP 200')
    return response.json()


def find_advisories(entry: Package) -> list[str]:
    payload: dict[str, object] = {'package': {'ecosystem': 'npm', 'name': entry.name}, 'version': entry.version}
    advisory_ids: set[str] = set()
    tokens: set[str] = set()
    for _ in range(MAX_PAGES):
        page = query(payload)
        if not isinstance(page, dict) or set(page) - {'vulns', 'next_page_token'}:
            raise ValueError('Invalid OSV response')
        advisories = page.get('vulns', [])
        if not isinstance(advisories, list):
            raise ValueError('Invalid OSV advisory list')
        for advisory in advisories:
            advisory_id = advisory.get('id') if isinstance(advisory, dict) else None
            if not isinstance(advisory_id, str) or not ADVISORY_ID.fullmatch(advisory_id):
                raise ValueError('Invalid OSV advisory identifier')
            advisory_ids.add(advisory_id)
        if 'next_page_token' not in page or page['next_page_token'] == '':
            return sorted(advisory_ids)
        token = page['next_page_token']
        if not isinstance(token, str) or len(token) > 2048 or token in tokens:
            raise ValueError('Invalid or repeated OSV cursor')
        tokens.add(token)
        payload = {**payload, 'page_token': token}
    raise ValueError('OSV pagination exceeded scan budget')


def main() -> int:
    try:
        packages = load_inventory(ROOT)
    except (OSError, ValueError):
        print('Unable to verify the vendored dependency inventory')
        return 2
    vulnerable = incomplete = False
    for entry in packages:
        try:
            advisories = find_advisories(entry)
        except (ValueError, requests.RequestException):
            print(f'{entry.name}@{entry.version}: scan incomplete')
            incomplete = True
            continue
        for advisory_id in advisories:
            print(f'{entry.name}@{entry.version}: {advisory_id} (https://osv.dev/vulnerability/{advisory_id})')
        vulnerable |= bool(advisories)
    if incomplete:
        return 2
    if vulnerable:
        return 1
    print(f'No known OSV advisories for {len(packages)} vendored npm packages')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
