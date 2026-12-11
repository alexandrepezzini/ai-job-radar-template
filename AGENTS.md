# AI Job Radar agent context

AI Job Radar collects remote jobs, applies eligibility and matching rules, and delivers alerts and private review snapshots. The public template contains synthetic fixtures. Runtime GitHub Actions operate in verified private copies.

Before planning, editing, committing, or opening a PR, assess the change against the seven engineering perspectives below. Read the nearest task-specific context, and respect the task's read and write boundaries.

## Stack and project map

- Python 3.12+ with locked runtime dependencies, Ruff, mypy, Bandit, and unittest. Browser audits use Node 22.19+ and Chrome or Chromium.
- `job_monitor.py` owns posting collection and matching. `weekly_audit.py` owns weekly diagnostics and company discovery. `ats_registry.py` and `career_pages_registry.py` persist discovery state.
- `web_setup.py` and `wizard_i18n.py` serve the local setup wizard. `docs/` contains the published browser UI. Keep visible and assistive copy in `wizard_i18n.py` or `i18n.py` as appropriate.
- `tests/` and `matching_evaluation/` contain offline tests. `.github/workflows/tests.yml` defines GitHub checks.
- [Architecture decision records](docs/adr/) capture accepted decisions. Append a dated amendment or link a superseding ADR when a decision changes.
- Load the [release skill](.agents/skills/release/SKILL.md) when preparing, approving, tagging, or publishing a release. Human gate G3 governs publication.

## Engineering perspectives

| Perspective | Rules |
| --- | --- |
| Software engineering and types | Type all new or changed Python parameters and return values. Narrow dynamic values before accessing them. Prefer precise types such as `TypedDict`, `Literal`, and `Sequence`. Find affected callers and tests with `git grep` when changing a contract. Isolate mutable state and restore unavoidable temporary changes on failure. |
| Application security | Use `DirectHTTPSClient`, `https_target`, and a scoped `host_policy` for outbound HTTPS. Preserve DNS pinning and per-hop host validation, and reject cross-origin redirects. Apply `sanitize_untrusted_text` and isolate model input in `<untrusted_data>`. Preserve CSP nonces, `X-Setup-Token`, `Origin` and `Sec-Fetch-Site` validation, HTML escaping, and bounded `Content-Length` checks before reading bodies. Keep PDF parsing in the bounded worker and preserve size, text, and timeout limits. |
| Privacy | Keep private-repository guards fail-closed. Redact personal data locally with `sanitize_pii`. Retain only aggregate company counts from `Connections.csv`. Use synthetic fixtures. Exclude credentials, raw résumés, unredacted input, and token-bearing URLs from diagnostics. |
| DevSecOps | Pass the complete staged preflight before committing or sending changes for review. Preserve CI and supply-chain controls. Any new `# type: ignore` or `# nosec` requires explicit, documented justification. |
| UI, UX, and accessibility | Use unique IDs, valid label and ARIA references, valid markup, and nonce-authorized listeners. Keep keyboard navigation, visible and unobscured focus, responsive reflow, loading and error handling, and locale parity. Use `aria-busy` and reset dependent state when inputs change. Verify the affected browser flows with synthetic fixtures. |
| QA and reliability | For behavior changes, write a failing test in `tests/` or `matching_evaluation/` before production edits. Confirm the intended failure, make the smallest fix, rerun the test, then refactor. Keep unit tests offline with synthetic fixtures. |
| Recruiting and matching | Honor the Formula Lock. Describe `fit_percent` as a prioritization heuristic. Keep mandatory eligibility, lexical and skills scoring, referral tie-breaking, and manual-review diagnostics distinct. |

## Verifiable invariants
**Offline ↔ Online Feature Parity** — Deliver each user-facing feature in the browser suite and in the local UI or CLI. Document exceptions required by browser sandbox or CSP boundaries.

| Invariant | Verification |
| --- | --- |
| This context stays at or below 150 lines | `wc -l AGENTS.md` |
| Formula Lock is documented and preserved | `grep -F "Formula Lock" AGENTS.md`. For matching changes, inspect the formula diff and run the matching evaluation suite via preflight. |
| Runtime gates stop when GitHub cannot confirm a private target | Preserve `verify_private_repo_guard` and `enforce_private_actions_guard`. Exercise the denied and unavailable paths with offline fixtures. |
| Discovery budgets and cooldown stay bounded | [ADR-005](docs/adr/ADR-005-recursive-career-discovery.md). Run `python3 -m unittest discover -s tests -p 'test_career_discovery.py'` in an offline namespace. |
| UI fits at 375 px with targets at least 24 × 24 px | Confirm `scrollWidth <= innerWidth`, valid interactive targets, and keyboard behavior in Chromium. |
| Visible and assistive text supports `en-US`, `pt-BR`, and `es-MX` | Verify the changed flow in each locale. Keep existing theme and interaction tests. |
| The staged patch passes the repo gate | `./scripts/preflight.sh` exits 0. Record blocked or skipped checks explicitly. |

## Working commands

Use scoped reads and diffs. Start wizard work with the relevant docs, local setup, locale, and UI tests. Ask before expanding an explicit scope boundary. During iteration, run only the relevant tests. For example, use this Linux command for discovery work with an active Python 3.12 environment:

```bash
unshare -Urn python3 -m unittest discover -s tests -p 'test_career_discovery.py'
```

Stage only intended files. Activate an environment with the repository's runtime and development requirements and put zizmor and Gitleaks on `PATH`. Before committing, pushing for review, or opening or updating a PR, run:

```bash
./scripts/preflight.sh
```

Preflight runs Ruff, mypy, Bandit without a severity filter, the locked-dependency audit, offline zizmor, redacted Gitleaks history and staged scans, and both unit suites. The vulnerability database needs network access. Unit suites require OS network isolation via `sandbox-exec` on macOS or `unshare` with user and network namespaces on Linux. Re-run the gate when the staged patch changes or after fixing a failure. GitHub required checks also apply.

### UI verification

Run the separate Chromium/axe-core and `ui-quality` checks in [.github/workflows/tests.yml](.github/workflows/tests.yml) for UI changes. Install the audit tooling first, then run with an existing Chrome or Chromium executable:

```bash
npm ci --prefix scripts/ui-quality --ignore-scripts --no-audit --no-fund
CHROME_PATH=/path/to/chrome PYTHON=python3 node scripts/audit_ui_quality.mjs
```

The synthetic audit serves the guide, private viewer without a session, five profile steps, and three setup steps on loopback. It blocks non-fixture requests. CI additionally isolates networking to loopback. Never use real credentials, uploads, or private dashboards in the audit.

Check light and dark themes at 1280×800 and 375×812. Lighthouse navigation minimums are 95 for accessibility and best practices and 90 for performance and SEO, with performance measured without Lighthouse throttling. Post-navigation snapshots require accessibility of at least 95. Require zero Pa11y HTML_CodeSniffer WCAG2AA errors and zero configured axe-core violations. Track Pa11y warnings and notices separately. Fail on unexpected requests, page exceptions, unverified states, viewport mismatch, or overflow.

## Safety and review

- Before changing credentials, uploads, model input, outbound requests, or another trust boundary, record the assets, data flow, abuse cases, mitigations, and a negative regression. Describe changes in collection, destination, retention, or deletion.
- Set explicit request and time budgets. Use allowlisted diagnostics such as source, stage, status, and counts. Distinguish partial coverage, unavailable sources, and complete empty results.
- In a PR, describe user impact, verification and negative paths, migration or recovery steps, residual risks, and checks still pending or unrun.

## Known pitfalls

- Preflight requires installed tools and stops at its first failure. A skipped check provides no pass evidence. The browser audit complements the offline unit suites.
- Automated accessibility results describe only the tested flows. They do not establish WCAG conformance. Report snapshot accessibility separately from navigation scores.
- Retained Git history can contain previous versions of state, profile, or résumé files after deletion from the tip. See [SECURITY.md](SECURITY.md) for data and credential handling.

## Glossary

- **Formula Lock** — Preserve the 70/30 skills-to-lexical weights, denominator floor of 4.0, fallback of 0.35, lexical multiplier of 1.8, and 40% threshold in the `job_monitor.py` matching contract.
- **Fail-Closed** — Deny an operation when a required safety check fails or cannot establish permission. For example, private-repository verification must succeed before handling private runtime state.
