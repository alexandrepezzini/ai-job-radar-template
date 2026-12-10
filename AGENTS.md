# AI Job Radar engineering contract

Before planning, editing, committing, or opening a pull request, assess the change against all seven perspectives below. For behavior changes, follow red-green-refactor and do not commit, push for review, or open a PR until the required gate is green. Report blocked checks explicitly; a skipped check is not a pass.

## Seven mandatory perspectives

1. **Software engineering and type safety.** Use Python 3.12+ and explicit parameter and return types on new or modified functions. Narrow dynamic or untrusted values before accessing them (`isinstance`, `TypeGuard`, or typed accessors). Use `TypedDict`, `Literal`, `Sequence`, or other precise types where useful. If a signature or return shape changes, find all callers and tests with `git grep` and update them together. Avoid in-place global mutation; isolate state and restore any unavoidable temporary changes even on failure. No mypy errors.
2. **Application security.** Use `DirectHTTPSClient`, `https_target`, and a scoped `host_policy` for outbound requests. Do not fetch untrusted URLs through raw `requests` or allow cross-origin redirects. Sanitize model input with `sanitize_untrusted_text` and isolate it in `<untrusted_data>`. Preserve CSP nonces, `X-Setup-Token`, `Origin` and `Sec-Fetch-Site` validation, HTML escaping, and bounded `Content-Length` checks before reading request bodies.
3. **Privacy.** Preserve fail-closed private-repository checks (`verify_private_repo_guard`, `enforce_private_actions_guard`). Never log credentials, tokens, raw résumés, or unredacted input. Redact personal data locally using `sanitize_pii`; retain only aggregate company counts from `Connections.csv`. Use synthetic fixtures, never private profiles or credentials, in this repository.
4. **DevSecOps.** Run the complete preflight below. Fix failures without weakening checks. Do not add a `# type: ignore` or `# nosec` without an explicit, documented justification. Keep existing CI and supply-chain protections intact.
5. **UI, UX, and accessibility.** Use unique IDs, valid label and ARIA references, valid markup, and nonce-authorized event listeners, never inline event attributes. Localize all visible and assistive text in `wizard_i18n.py` or `i18n.py` for `en-US`, `pt-BR`, and `es-MX`. Check at 375 px with no horizontal overflow (`scrollWidth <= innerWidth`), use interactive targets at least 24 by 24 px, expose busy state with `aria-busy`, and reset dependent UI state when inputs change. For UI changes, verify the affected flow in a browser and run the Chromium/axe-core check; unit tests do not establish WCAG conformance.
6. **QA and reliability.** For behavior changes, write a failing test in `tests/` or `matching_evaluation/` before production edits. Confirm it fails for the intended reason; implement the smallest fix, rerun, then refactor. Run unit tests offline with synthetic fixtures and no live service calls.
7. **Recruiting and matching.** Describe `fit_percent` as a prioritization heuristic, not a universal ATS score or hiring guarantee. Keep mandatory eligibility, lexical and skills scoring, referral tie-breaking, and manual-review diagnostics separate.

## Design and PR review checklist

- For changes to trust boundaries, credentials, uploads, AI input, or outbound requests, document the assets, data flow, abuse cases, and mitigations before editing. Include a negative or failure-path regression. Preserve DNS pinning and per-hop host validation and keep PDF parsing in the bounded worker with existing input, text, and timeout limits.
- Document data collection, destination, retention, and deletion when they change. Use allowlisted diagnostic fields such as source, stage, status, and counts; do not log payloads, secrets, or token-bearing URLs. Separate partial results, unavailable sources, and complete empty results. Keep time and request budgets explicit for integrations.
- In a PR, describe the user impact, verification evidence (including negative paths), and any migration or recovery steps. Identify checks not run and residual risks; do not call a pending check green. For UI changes, verify keyboard navigation, visible and unobscured focus, reflow, language parity, and loading/error states with synthetic data. Report automated accessibility checks as scoped evidence, not conformance.

## Pre-commit and pre-PR gate

Stage only intended files, activate a Python 3.12 environment with the repository's runtime and development requirements, and put zizmor and Gitleaks on `PATH`. Run from the checkout:

```bash
./scripts/preflight.sh
```

The script runs Ruff, mypy, Bandit without a severity flag, a locked-dependency audit, offline zizmor, redacted Gitleaks checks of history and staged changes, and both unittest suites. The dependency audit requires access to a vulnerability database; unit tests must not use that network access. The script requires OS-level network isolation (`sandbox-exec` on macOS, or `unshare` with user and network namespaces on Linux) and stops if isolation cannot be established. Do not run the optional browser audit as a substitute for the unit suites. For UI changes, also run the separate Chromium/axe-core check described in `.github/workflows/tests.yml`.

The script does not install dependencies, edit source files, or change Git state. It stops on the first failure. Re-run after addressing failures or changing the staged patch. A passing local gate does not replace required GitHub checks.

## Context & Token-Efficiency Protocol

1. Scope file discovery and edits to the active subsystem. For web onboarding or wizard tasks, start with `AGENTS.md`, the relevant `docs/` pages and assets, `web_setup.py`, `wizard_i18n.py`, and their corresponding UI and accessibility tests. Do not read unrelated collectors or evaluation modules. If a necessary contract falls outside an explicit scope boundary, ask before expanding that boundary.
2. During red-green-refactor, run only the targeted unit or browser tests relevant to the change, offline with synthetic fixtures. Stage the final patch, then run `./scripts/preflight.sh` once at the end before committing or opening or updating the PR. If it fails, fix the failure and rerun the gate before publishing.
3. Prefer `git grep`, scoped diffs, and line-ranged reads. Keep tool output focused; do not dump full files or broad logs when a small excerpt answers the question.
