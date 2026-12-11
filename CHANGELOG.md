# Changelog

## Unreleased

## v3.2.0 (planned for 2026-12-11 UTC, pending publication)

### Added

- [#72](https://github.com/alexandrepezzini/ai-job-radar-template/pull/72) adds opt-in local private mode in `scripts/configure_private_mode.py`. Unredacted résumés carry a local-only marker that blocks Gemini use until they are redacted again. Named LinkedIn connections are optional in local alerts and private job cards.
- [#73](https://github.com/alexandrepezzini/ai-job-radar-template/pull/73) adds evidence-grounded ATS tailoring through the browser optimizer, private job cards, the local wizard, and `resume_optimizer.py`. Keyword gaps stay separate from résumé evidence.
- [#74](https://github.com/alexandrepezzini/ai-job-radar-template/pull/74) adds in-memory scan diagnostics for the posting funnel, mandatory rejections, demanded skills, and skill gaps. The monitor publishes aggregate counts and labels in the private snapshot and Actions step summary.
- [#77](https://github.com/alexandrepezzini/ai-job-radar-template/pull/77) adds **Apply / View job** to private job cards and bounded Glassdoor discovery to the weekly audit. A candidate review URL requires an exact employer slug and matching website evidence before it can appear in alerts or the viewer.

### Changed

- [#74](https://github.com/alexandrepezzini/ai-job-radar-template/pull/74) schedules the enabled Sunday audit at 11:30 UTC, 47 minutes before the monitor. First scan dispatches the monitor directly.
- [#75](https://github.com/alexandrepezzini/ai-job-radar-template/pull/75) passes the active setup token to the private viewer through a one-time same-tab handoff. The viewer deletes the storage entry on startup and waits for the user to select **Load**.
- [#76](https://github.com/alexandrepezzini/ai-job-radar-template/pull/76) unifies résumé drafting and ATS checks in the browser’s Step 2 studio with one Gemini key. The browser and local wizard suggest adjacent titles offline, and the browser can request Gemini suggestions after explicit consent. The setup guide groups the ATS optimizer with the other online tools.

## v3.1.0 (published 2026-12-11 UTC)

- Expanded the LinkedIn Connections export instructions and added optional Glassdoor company review links in alerts and the private reader. Links are limited to verified employer entries; unmatched companies show no link.

- Added browser-local LinkedIn Connections import (top 150 company counts only), advanced profile filters, and additional identifier, name and address redaction. Adopting a Gemini draft refreshes automatic profile suggestions without overwriting manual values.
- Selecting Telegram or Gmail after publishing no-alert settings no longer requires restarting publication: after explicit confirmation and successful encrypted secret writes, the wizard updates only the saved notification channel. Added offline schema-parity and Chromium journey tests.

- Organized browser setup into five steps with backward navigation, clearer alerts and credential guidance, and exact-run tracking when GitHub returns an execution ID. Added a two-hour UTC cadence (`17 */2 * * *`) as an optional schedule.
- Improved skill-tenure inference across dated employment without counting overlapping months twice. Added editable redacted previews to the local wizard and re-sanitization before saving, including removal of recognized Atlassian export metadata.
- Added semantic status banners and an offline Lighthouse, Pa11y, and axe-core quality gate across desktop and mobile layouts in light and dark schemes.

- Added a private browser reader for approved jobs and weekly audits. Match snapshots retain up to 100 distinct postings across runs, showing their first discovery date within the retained history. Filter by text, company, location, source or discovery window (3, 7 or 15 days), and sort by newest or internal triage priority. Notifications are optional.
- Moved structured fields to the top of browser profile review. Added Atlassian export metadata cleanup, redaction highlighting, character and removal counts, and PDF line-break cleanup.
- Promoted browser setup, added private repository URL input and optional cron synchronization, improved Gemini fallback and error guidance, and added a copyable token checklist and tab-only credential reuse. Storing a Gemini key for weekly audits requires its own opt-in.
- Relicensed project-authored material from CC BY 4.0 to MIT. Vendored third-party assets retain their respective licenses.

- [#9](https://github.com/alexandrepezzini/ai-job-radar-template/pull/9), [#10](https://github.com/alexandrepezzini/ai-job-radar-template/pull/10), [#11](https://github.com/alexandrepezzini/ai-job-radar-template/pull/11): Added the offline pilot labeling rubric, reviewer and collection templates, ranking sensitivity diagnostics, and sheet preflight validation. These do not change production matching.
- [#12](https://github.com/alexandrepezzini/ai-job-radar-template/pull/12): Prioritized current Gemini structured-output models and added fallback to another advertised model after an HTTP 404.
- [#13](https://github.com/alexandrepezzini/ai-job-radar-template/pull/13), [#14](https://github.com/alexandrepezzini/ai-job-radar-template/pull/14): Clarified fine-grained token permissions and added optional web-only publication of the two reviewed profile files to the verified private default branch.
- [#15](https://github.com/alexandrepezzini/ai-job-radar-template/pull/15): Expanded job-source coverage and bounded pagination, and added audit diagnostics and optional LinkedIn post leads for manual review.
- [#16](https://github.com/alexandrepezzini/ai-job-radar-template/pull/16): Carried the Gemini preview key into final setup without carrying over consent.
- [#17](https://github.com/alexandrepezzini/ai-job-radar-template/pull/17): Added skill duration inference from dated employment and manual-review audit tables for postings surfaced by description or skill evidence.
- Wizard integrity: Preserve employment headings during redaction so dated experience can be recognized, and avoid silently truncating the combined résumé and Growth document to 60,000 characters when reusing the local sanitized file.
- Posting identity: Distinguish separate requisitions that share a company and title, and prefer the copy that makes it further through the scan when a posting is repeated. Retained title-only history still prevents repeat alerts until it expires, and may also suppress a new requisition with the same title during that window.
- Source collection telemetry: Added weekly audit diagnostics for bounded collection status, description coverage, failure counts, and pagination stops. Request caps, scoring, and notification text are unchanged.

## v3.0.0 (published 2026-12-08 UTC)

[GitHub release](https://github.com/alexandrepezzini/ai-job-radar-template/releases/tag/v3.0.0) · [Tagged README](https://github.com/alexandrepezzini/ai-job-radar-template/blob/v3.0.0/README.md)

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
