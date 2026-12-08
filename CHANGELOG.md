# Changelog

## v3.0.0 (unreleased)

### Breaking changes and migration

1. Update code and dependencies in your **private** copy. For a manually maintained copy, copy the updated files under `.github/workflows/` and `scripts/`, the dependency lock, and the matching Python modules together. Reapply your cron settings rather than overwriting them blindly. Run the tests before enabling scheduled jobs.
2. The CLI entry point is now `python setup_wizard.py`; `setup.py` is no longer a runnable wizard. Python 3.12 or later is required.
3. `/schedule` saves a preference and displays the cron expression. It does not edit or commit workflow YAML. `/update` then `/update confirm` returns the official releases link for manual review; it does not install code or create a pull request.
4. Wizard provisioning requires an optional fine-grained GitHub token scoped to the private copy, or manual setup of Actions secrets. Existing Gemini users must opt in explicitly again. Having an API key alone does not grant consent.
5. The weekly audit queues role suggestions in `state/pending_roles.json`. Use `/accept_roles 1` (with the desired indexes) or `/reject_roles`; existing roles are not removed when adding approved roles. Verified ATS boards live in `state/ats_registry.json` without rewriting `config.py`.
6. Existing seen-job hashes remain recognized while their entries are retained. The monitor migrates legacy records and expires current seen-job state after 90 days. Do not delete `seen_jobs.json` to migrate, or old jobs may be sent again.

### Improvements

- More reliable source reading, timezone and salary matching, referral tie-breaking, and delivery-aware deduplication.
- Localized setup and ChatOps, `/settings` without secrets, focus-aware validation, and an isolated Chromium and axe-core accessibility check.
- Private-repository checks, per-run local setup tokens, strict private-chat authorization, and safer HTTPS requests and uploads.
- Single-writer state paths except the role queue, which is shared by serialized workflows. Hash-locked runtime dependencies and pinned CI actions.
- Résumé drafts are not sent in Telegram messages. Drafts flag numbers not found in the source for review.
- Setup and Telegram dispatch target the private repository's configured default branch rather than assuming `main`. Workflows use the profile already on that branch, not files just saved by the wizard.
- The radar's match score measures fit between a profile and a job posting. It is not a score from an employer's applicant tracking system.

The main project license remains CC BY 4.0. The optional axe-core test fixture has separate upstream license notices.
