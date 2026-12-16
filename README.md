# AI Job Radar

[![CI Security, SAST & Unit Tests](https://github.com/alexandrepezzini/ai-job-radar-template/actions/workflows/tests.yml/badge.svg)](https://github.com/alexandrepezzini/ai-job-radar-template/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Find remote job opportunities and review them in your browser, with optional Telegram or Gmail alerts. Python runs the monitor and audit on GitHub Actions in your private copy, so there is nothing to install to use the browser tools. The interface is available in English, Brazilian Portuguese, and Mexican Spanish.

1. **[Set up your profile in the browser](https://hunter.p3zz1n1.com/profile.html).** Review and publish your profile to your private copy, or download it for manual upload.
2. **[Open the private jobs and audit reader](https://hunter.p3zz1n1.com/jobs.html).** After the first successful workflow runs, connect your private copy using the one-time wizard handoff or a separate fine-grained token scoped to that copy with `Contents: Read` and `Metadata: Read`. Browse up to 100 approved jobs, ordered by when they were first found within the retained history. Filter by text, company, location, source, or discovery date (last 3, 7, or 15 days), and sort by newest or internal triage priority. That priority is a heuristic, not a universal ATS score or hiring guarantee. Audit suggestions are for manual review only.

The Python 3.12 instructions below are an alternative. The local wizard also lets you review and edit redacted résumé and Growth text before saving. Redaction is not anonymization: review your text before publishing.

## What's new in v3.2.0

The v3.2.0 release, published 2026-12-11 UTC, brings the résumé and ATS studio into Step 2, adds target-title suggestions, and shows scan diagnostics and an **Apply / View job** action in the private reader. See the [changelog](CHANGELOG.md) for all changes.

**New to Git or the terminal? Start with the [interactive setup guide](https://hunter.p3zz1n1.com/)** (Windows, macOS, and Linux; English, Brazilian Portuguese, and Mexican Spanish). It can start the local wizard without Git. If Pages is not published yet, use the manual instructions below.

The terminal-based option downloads the public template to a new local folder. The guide itself never asks for credentials.
Local setup does not require a GitHub account. Scheduled searches require your own private copy with GitHub Actions
enabled. Telegram and Gmail credentials are only needed if you want notifications. Without them, start the monitor manually in GitHub Actions or wait for its schedule. Never publish personal files to the public template. The optional GitHub owner
and repository name are passed to the wizard for that launch only. For a later launch without Git, set
`AI_JOB_RADAR_SETUP_REPO` to `owner/repo` before starting `web_setup.py` again from the same folder. Publishing still
requires a fine-grained token and explicit confirmation of the verified private destination and branch.

<!-- Maintainers: publish the public guide from Settings > Pages > Deploy from a branch > main > /docs. -->

**Prefer not to install anything?** Use the [browser profile builder](https://hunter.p3zz1n1.com/profile.html). It reads PDF, Markdown, and plain text on your device, then downloads your reviewed `user_profile.json` and `sanitized_resume.md`. Enter skills and years manually. Download the files locally or explicitly publish both with a short-lived fine-grained token scoped to your verified private copy. Publishing replaces those two files on the default branch in one commit; GitHub retains past versions in Git history. After publication, you can separately configure Telegram or outgoing Gmail credentials as encrypted Actions secrets, then request the first monitoring run. These optional steps require Secrets: Read and write and Actions: Read and write respectively. Enable Actions in the private copy and review the run there; acceptance does not confirm delivery. Optional browser Gemini actions send only the redacted excerpt you approve. Review the excerpt before sending it.

## Prerequisites and setup

For the manual setup below, you need Python 3.12 or later, Git, a GitHub account, and a **private** repository created with **Use this template**. Keep the template itself free of personal data. Runtime workflows fail closed if GitHub cannot confirm your copy is private.

1. Clone your private copy, then create and activate a virtual environment:
   ```bash
   python3.12 -m venv .venv
   source .venv/bin/activate
   python -m pip install --require-hashes -r requirements.lock
   python web_setup.py
   ```
   On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`. For terminal setup, use `python setup_wizard.py` instead of `python web_setup.py`.
2. **Save locally first.** Open the private setup URL printed in your terminal. Upload a résumé PDF and, optionally, a Growth or achievements document. Choose your role, region, work hours, and notification channel. Leave the GitHub token blank and select **Save & Test**. Keep raw uploads in the ignored `uploads/` directory.
3. **Review, then publish.** Inspect `sanitized_resume.md` and `user_profile.json` locally. Redaction can miss details, so do not publish either file if it contains information you want to keep out of Git. For optional web publication, reopen setup, keep the reviewed settings without reuploading, and re-enter your notification credentials and fine-grained GitHub token. Verify the private repository and default branch shown, confirm publication, and select **Save & Test** again. The web wizard commits only those two files, together. If you change the profile inputs, save locally and review the new output before publishing. Alternatively, publish the reviewed files manually. The CLI can provision secrets but cannot publish profile files; neither wizard publishes workflow YAML.
4. Close the local wizard when finished. Do not share the setup URL or its token.

### Upload limits

- Résumé PDF: up to 5 MiB and 15 pages.
- Optional Growth or achievements document: up to 5 MiB, with a 40-page limit for PDF. Markdown (`.md`) and plain text (`.txt`) are also accepted for Growth.
- PDF extraction is capped at 512 KiB of UTF-8 text per PDF before sanitization. Each new résumé or Growth document contributes up to 60,000 characters of sanitized text.
- The full web request is limited to 16 MiB, including all files, fields, and multipart overhead. The optional LinkedIn `Connections.csv` has its own 10 MiB file limit, but still counts toward that web request limit.

The combined saved `sanitized_resume.md` must be valid UTF-8 and no larger than 256 KiB. If it exceeds that limit, the wizard rejects the save instead of silently publishing a truncated copy.

### Updating skill experience from your résumé

If you set up your profile before employment-based inference was added, rerun the updated wizard and reupload your original résumé PDF (and the original Growth document, if used). Saving without a new upload can keep the previously saved `experience_years` values. Uploading the original also lets the updated redaction preserve employment headings that may have been lost in the previously sanitized file. Review the regenerated `experience_years` before publishing both files again.

For recognized skills, an explicit duration such as `Python (3 years)` takes precedence. Otherwise, the wizard estimates whole years for skills mentioned under recognizable dated jobs. It counts overlapping job periods only once per skill. A skill mention without a usable duration can remain in the profile with zero years; that records a known skill, not evidence that it meets a posting's minimum. Use clear employment headings and month/year ranges where possible, and treat inferred years as estimates.

### Optional local private mode

Run the helper from the root of your own private GitHub clone. Supply a fine-grained token scoped to that clone with read access to repository metadata as `PRIVATE_MODE_GITHUB_TOKEN`. The helper checks the actual Git origin and verifies its visibility with GitHub before reading uploads. It writes files locally.

```bash
python -m scripts.configure_private_mode --connections /path/to/Connections.csv
python -m scripts.configure_private_mode --resume /path/to/resume.pdf --no-redact
```

Importing connections saves aggregate counts and up to 10 names per company for up to 150 companies. If you later publish that profile to your private default branch, configured Telegram or Gmail alerts and the private match snapshot can include those names. Remove `network_connection_names` from the profile to return to count-only mode. The next export clears names from the current snapshot. Existing messages and Git history retain earlier exports.

With `--no-redact`, PDF, Markdown, and text résumés are saved to `sanitized_resume.md` with their personal information intact and a local-only marker. Keep that file out of commits and uploads. The weekly audit and résumé optimizer refuse Gemini while the profile flag is set. The file marker also blocks use of the saved résumé if the profile flag is missing. Leave the marker in place. Re-run the helper with `--resume` and omit `--no-redact` to replace the local file with the redacted version. The browser wizard keeps its default anonymous counts and redaction.

### Run a workflow manually

In your private copy, open **Actions**, select a workflow, and choose **Run workflow**. Select the repository's actual default branch, as shown on GitHub. It may be named `main` or something else. The runtime jobs skip non-default refs and check out the default branch. Before dispatching, verify that `user_profile.json`, `sanitized_resume.md`, and any workflow changes you want to use are on that branch, not just in your local checkout or a feature branch.

The monitor also runs on pushes that change one of its configured source, configuration, or workflow paths, but only when the default branch is named `main`. For a private copy with a different default branch name, use the schedule or **Run workflow**. Publishing only `user_profile.json` or `sanitized_resume.md` does not start a push-triggered scan.

### Notification and AI credentials

- **Telegram:** Use the official [@BotFather](https://t.me/BotFather) and `/newbot` to create a bot. Open a private chat with your bot and send a message. Retrieve the private chat's numeric `message.chat.id` via the [official Telegram Bot API `getUpdates` method](https://core.telegram.org/bots/api#getupdates), or check the setup prompts. Never paste the bot token into a third-party ID tool or share the request URL. Set `TELEGRAM_TOKEN` and `TELEGRAM_CHAT_ID`.
- **Gmail:** Enable Google 2-Step Verification and create a dedicated [App Password](https://support.google.com/accounts/answer/185833) if your account permits it. Set `GMAIL_USER` to your Gmail address and `GMAIL_APP_PASSWORD` to the app password, not your account password.
- **Gemini (optional):** Get an API key from [Google AI Studio](https://aistudio.google.com/apikey), set `GEMINI_API_KEY`, and explicitly opt in during setup. An API key or older profile setting alone does not count as consent. The web preview asks separately for one-time consent.

### Optional GitHub secret provisioning

Under **Settings > Developer settings > Personal access tokens > Fine-grained tokens**, create a token with a short expiry. Select only your private copy and grant repository permissions **Secrets: Read and write** and **Metadata: Read**. Add **Actions: Read and write** only if you want to dispatch workflows from the wizard. Enter the token at the wizard's hidden prompt. It is not saved or taken from your keychain. If any secret write fails, no workflow is dispatched. Successful writes are not rolled back; check the results before retrying. Revoke the token when finished.

For optional publication in the web wizard, also grant **Contents: Read and write**. The wizard shows the verified private repository and default branch before you confirm. Both files become part of Git history, so review them before publishing. The wizard does not bypass branch protection. If you request an immediate run, it dispatches only after it confirms that publication succeeded. Otherwise, publish manually and run the workflows from GitHub Actions.

To provision manually, leave the token blank and add the credentials under **Settings > Secrets and variables > Actions** in your private repository. Never commit credentials.

## Schedule and GitHub Actions minutes

The checked-in defaults run the monitor daily, the audit weekly, and Telegram polling every three hours at minute 42 UTC. To poll immediately, use **Actions > Remote Telegram ChatOps > Run workflow** (`workflow_dispatch`) in your private repository. On a private GitHub Free repository, the included allowance is normally **2,000 Actions minutes per month**, shared at the account level. A billable job is rounded up to a whole minute. In a 30-day month, with all default schedules active, that is about **274 to 275 one-minute jobs** (240 polling, 30 monitor, and 4 to 5 audit), before any longer runs, CI, or manual dispatches. Check your [GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions) for current allowances and actual usage.

With Gemini off, setup comments out the stock weekly cron in the local `.github/workflows/weekly_audit.yml`. This does not disable a cron already committed to GitHub. Review the local workflow diff and apply any intended change separately on the private repository's default branch. Manual dispatch remains available, and the audit can still produce its report without Gemini. Review any customized cron independently.

`/schedule` prints the cron line to apply manually; it does not edit workflow YAML. `/settings` shows non-secret preferences, and `/help` shows commands and examples. The radar match score estimates how closely a job posting matches your profile. It is not a score from an employer's applicant tracking system (ATS). Referral counts only break ties; they don't increase the radar score.

### Weekly audit suggestions

The full `weekly_audit_report.md` is committed to the private repository by the workflow when persistence succeeds. Git history can retain older reports, including posting links and profile-derived skill matches or gaps. Telegram, if configured, receives a summary, not the full report.

The report can suggest jobs outside your title scope for manual review when a description identifies a configured target role or at least two profile skills match requirements or responsibilities. The postings must pass the other mandatory filters. The report can show explicit duration gaps; it does not score these suggestions as eligible matches, send them as job alerts, or change your filters. These tables do not require Gemini. Separately, with Gemini enabled and configured, the audit can queue role suggestions. Approve selected suggestions with `/accept_roles 1` (or `/accept_roles 1 3`), or discard the batch with `/reject_roles`.

## Where your data goes

| Destination | Data and considerations |
| --- | --- |
| Local machine | The wizard processes uploads locally, except for requests you explicitly opt into. It stores a profile and sanitized résumé; direct identifiers are removed where detected, but the result is still personal data. Connections CSV uploads are processed in memory; only company counts are saved. The generated `optimized_resume_suggestion.md` is ignored. |
| GitHub | If you publish them, the private repository and Git history store your profile, sanitized résumé, and runtime state. Repository secrets are separate from Git. Private Actions run summaries may contain job digests. Current seen-job state expires after 90 days; previous revisions can remain in Git history. |
| Google Gemini | Only when enabled: sanitized profile and relevant job text may be sent for auditing or résumé suggestions. Review [Google's current API terms](https://ai.google.dev/gemini-api/terms), including treatment of data on the unpaid tier. For sensitive résumés, leave Gemini off or use the paid tier after reviewing its terms. |
| Telegram | When enabled, job alerts, command messages, and audit summaries use ordinary Telegram cloud chats, which are not end-to-end encrypted. |
| Gmail | When enabled, job digests pass through Gmail's SMTP service and remain subject to your email account's settings and retention. |

The existing automated LinkedIn job source is unofficial and can miss listings or stop working when LinkedIn changes or restricts it. Review LinkedIn's [terms](https://www.linkedin.com/legal/user-agreement) before use. The job source reads up to two pages in each of two title-query batches and requests details for up to six matching, non-stale listings per scan. It uses the application user agent and stops on access blocks or rate limits. It is separate from the optional Connections CSV import.

To include public LinkedIn post links for manual review in the weekly audit, set the repository Actions variable `LINKEDIN_POST_LEADS` to `1` in your private copy. This opt-in sends up to four target role titles to Bing. It sends no profile document or résumé, does not fetch the posts, and does not count them as jobs or send them as alerts. The audit also shows a per-source funnel, title-scope near misses without fit scores, and the best fit after mandatory filters.

### Job discovery coverage

Gupy uses up to eight role-derived queries in English and Portuguese, collects up to 20 listings per page, and prefers structured posting descriptions. It makes up to 12 fallback detail requests across all queries. We Work Remotely reads up to 25 items each from the Customer Support, DevOps/Sysadmin, and All Programming feeds. Neither source assumes that a remote job is open worldwide.

Gupy reads up to three listing pages per query when the portal provides valid pagination metadata. Himalayas follows up to five cursor pages. Jobicy follows up to three cursor pages and keeps its LATAM filter. SmartRecruiters reads up to three offset pages per company. Workday reads up to three pages for each of the first 12 distinct search terms per company. Workflow logs include page counts, returned postings, and a pagination stop reason. These limits prevent a single source from dominating the scan.

The weekly audit's **Source Health** table shows postings and recorded errors alongside collection status, description coverage, failure categories, and pagination stop reasons. Collection status applies to the bounded scan: `complete` means no problem or coverage limit was recorded and can include zero postings; `partial` means a recorded problem or limit reduced coverage; `unavailable` means no usable listing response was recorded despite an attempted collection. A normal stop, such as a feed returning no more results, is not a failure. `Not reported` means the collector did not supply the metric, not that its count was zero.

Description counts cover fetched postings before deduplication and filtering: `description` indicates collected description text, `title_location_only` indicates a listing fallback rather than a description, and `missing` indicates neither was recorded. These are indicators, not guarantees of text quality, complete market coverage, or job eligibility. Failure counts group recorded events, such as transport failures, HTTP errors, or invalid payloads. Pagination counts include normal endings and coverage limits. Telemetry does not change request caps, job scoring, or notifications.

The Workday collector checks the verified Kyndryl and Palo Alto Networks boards. The previous ServiceNow board returned HTTP 422 and is disabled until a replacement is verified. Workday logs distinguish HTTP errors, request failures, and unexpected posting payloads from successful empty searches.

The weekly audit also lists postings that were rejected only by title scope and whose descriptions explicitly identify a target role. These postings are for manual review: they are not scored or sent as alerts.

### Staggered batch collection, public catalog, and board self-healing

- **Staggered daily ingest and single consolidated dispatch:** In private copies, [`.github/workflows/job_ingest_batches.yml`](.github/workflows/job_ingest_batches.yml) distributes collection across six scheduled slices (`1/6`–`6/6`) with bounded per-batch time budgets and stages compact match candidates in `state/batch_staging.json`. [`.github/workflows/job_monitor.yml`](.github/workflows/job_monitor.yml) runs `python job_monitor.py --mode dispatch-or-full` once per day to deduplicate, export `data/latest_matches.json`, and deliver one consolidated digest without duplicate alerts.
- **Verified public catalog and Big Tech hybrid flow:** [`state/company_catalog.json`](state/company_catalog.json) tracks 543 public, non-PII technology, cybersecurity, outsourcing, and engineering company boards across 15 pinned HTTPS ATS/career adapters (`ats_adapters.py`). Proprietary Big Tech portals with aggressive anti-bot gates are covered alongside native alert workflows documented in [`docs/FAANG_AND_BIGTECH_ALERTS.md`](docs/FAANG_AND_BIGTECH_ALERTS.md).
- **Fail-closed board health and self-healing relocation:** During scheduled batches and weekly audits (`weekly_audit.py`), passive reachability tracking distinguishes HTTP `429`/`999` rate limits from genuine failures (`404`/`410` or repeated empty scans). Weekly sweeps or CLI checks (`python job_monitor.py --mode health [--check-all] [--dry-run]`) re-probe flagged endpoints, safely relocate rotten boards after SSRF, placeholder, and brand checks, or quarantine unrecoverable endpoints for 30 days.

### Preview additional roles before saving

On Step 2 of the web wizard, select **Find more roles** to check Himalayas, Jobicy, Remotive, and We Work Remotely with the existing listing limits. The preview shows up to 20 roles based on skills in job requirements and responsibilities. Select the roles you want and choose **Add selected roles**. This preserves existing titles and does not limit the final list to three. The preview does not publish your profile, send alerts, or send your résumé or credentials to a provider. Partial or unavailable sources are flagged.

Desired salary is informational: a posting can still pass if its pay is below your preference or is not disclosed. The alerts compare supported monthly estimates with your preference using the top of an advertised range, not a guaranteed offer. Salary does not change fit or ranking.

### Create a native LinkedIn job alert

On Step 2 and after saving, the web wizard can open a LinkedIn job search with up to the first five distinct titles shown, your region, and a remote-work preference. Confirm the filters and turn on **Set alert** on LinkedIn. The wizard does not create the alert, request mailbox access, or import LinkedIn notifications. The link only shares the displayed search terms and region with LinkedIn when you open it.

## Updating

Use `/update` then `/update confirm` within 10 minutes to get the official releases link, or review [releases](https://github.com/alexandrepezzini/ai-job-radar-template/releases) directly. These commands do not update code, create pull requests, or run tests. The latest published release is [v3.2.0, published 2026-12-11 UTC](https://github.com/alexandrepezzini/ai-job-radar-template/releases/tag/v3.2.0).

Update your private copy manually and copy workflow files and matching scripts together. Preserve customized cron values and verify the intended Sunday audit time before enabling the updated workflows. Run tests before enabling the workflows.

## Uninstall and delete data

Disable workflows, delete the private repository if it is no longer needed, and remove local clones, raw uploads, and generated files you no longer want. Revoke the fine-grained GitHub token; remove Actions secrets, delete or revoke the Telegram bot via BotFather, revoke the Gmail App Password and create a replacement only if needed, and revoke any Gemini key no longer in use. Delete chat messages and emails separately if appropriate.

Deleting `user_profile.json`, `sanitized_resume.md`, or `weekly_audit_report.md` from the latest commit does not erase prior versions. If keeping the repository, follow GitHub's [guide to removing sensitive data with git-filter-repo](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository). History rewriting does not erase copies held in other clones, forks, or backups. Rotate exposed credentials first.

## Offline matching evaluation

The [evaluation kit](matching_evaluation/README.md) compares a frozen production baseline with one lexical scoring variant. It uses fictional profiles and local data, sends no alerts, and does not change the production formula.

See [SECURITY.md](SECURITY.md) for private vulnerability reporting and [CHANGELOG.md](CHANGELOG.md) for migration notes.

### Tailor a résumé for ATS

Open the [ATS Résumé Optimizer](https://hunter.p3zz1n1.com/ats-optimizer.html), use the tailoring action on a private job card, or open the ATS panel in the local setup wizard. The job card pre-fills selected terms from the description. Paste the full job description for a broader comparison. Review structure and missing job terms before exporting Markdown. The browser also supports printing to PDF. Optional Gemini tailoring requires reviewing and approving the exact redacted prompt. Check it for details that automatic redaction may miss.

For text or Markdown input, run `python3 resume_optimizer.py resume.md --job-file job.txt --output-md tailored.md`. You can add `--job-title`, `--company`, or `--gemini`. The last option prompts for approval before contacting Gemini and reads the API key from `GEMINI_API_KEY`.
