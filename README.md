# AI Job Radar

[![CI Security, SAST & Unit Tests](https://github.com/alexandrepezzini/ai-job-radar-template/actions/workflows/tests.yml/badge.svg)](https://github.com/alexandrepezzini/ai-job-radar-template/actions/workflows/tests.yml)
[![License: CC BY 4.0](https://img.shields.io/badge/License-CC_BY_4.0-lightgrey.svg)](https://creativecommons.org/licenses/by/4.0/)

Find remote job opportunities, compare them with your profile, and receive alerts by Telegram or Gmail. Python runs the monitor and weekly audit on GitHub Actions. Setup is available in English, Brazilian Portuguese, and Mexican Spanish.

## Prerequisites and setup

You need Python 3.12 or later, Git, a GitHub account, and a **private** repository created with **Use this template**. Keep the template itself free of personal data. Runtime workflows fail closed if GitHub cannot confirm your copy is private.

1. Clone your private copy, then create and activate a virtual environment:
   ```bash
   python3.12 -m venv .venv
   source .venv/bin/activate
   python -m pip install --require-hashes -r requirements.lock
   python web_setup.py
   ```
   On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`. For terminal setup, use `python setup_wizard.py` instead of `python web_setup.py`.
2. Open the private setup URL printed in your terminal. Upload a résumé PDF and, optionally, a Growth or achievements document. Choose your role, region, work hours, and notification channel, then select **Save & Test**. Keep raw uploads in the ignored `uploads/` directory.
3. Review `sanitized_resume.md` and `user_profile.json` locally before publishing. To publish from the web wizard, supply a fine-grained token, verify the private repository and default branch, confirm publication, then save. The wizard commits only those two files, together. If you skip publication, review and publish them yourself before running Actions. Review and apply workflow schedule changes separately; the wizard never publishes workflow files.
4. Close the local wizard when finished. Do not share the setup URL or its token.

### Upload limits

- Résumé PDF: up to 5 MiB and 15 pages.
- Optional Growth or achievements document: up to 5 MiB, with a 40-page limit for PDF. Markdown (`.md`) and plain text (`.txt`) are also accepted for Growth.
- PDF extraction is capped at 512 KiB of UTF-8 text per PDF before sanitization. Each new résumé or Growth document contributes up to 60,000 characters of sanitized text.
- The full web request is limited to 16 MiB, including all files, fields, and multipart overhead. The optional LinkedIn `Connections.csv` has its own 10 MiB file limit, but still counts toward that web request limit.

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

The default schedule runs the monitor daily, the audit weekly, and Telegram polling hourly. On a private GitHub Free repository, the included allowance is normally **2,000 Actions minutes per month**, shared at the account level. A billable job is rounded up to a whole minute. In a 30-day month, the default schedules represent about **754 to 755 one-minute jobs** (720 polling, 30 monitor, and 4 to 5 audit), before any longer runs, CI, or manual dispatches. Check your [GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions) for current allowances and actual usage.

`/schedule` prints the cron line to apply manually; it does not edit workflow YAML. `/settings` shows non-secret preferences, and `/help` shows commands and examples. The weekly audit proposes roles; approve selected suggestions with `/accept_roles 1` (or `/accept_roles 1 3`), or discard the batch with `/reject_roles`. The radar match score estimates how closely a job posting matches your profile. It is not a score from an employer's applicant tracking system (ATS). Referral counts only break ties; they don't increase the radar score.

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

Gupy uses up to eight role-derived queries in English and Portuguese. It prefers structured posting descriptions and bounds fallback detail requests across all queries. We Work Remotely reads up to 25 items each from the Customer Support, DevOps/Sysadmin, and All Programming feeds. Neither source assumes that a remote job is open worldwide.

Gupy reads up to three listing pages per query when the portal provides valid pagination metadata. Himalayas and Jobicy follow up to three cursor pages; Jobicy keeps its LATAM filter. SmartRecruiters reads up to three offset pages per company. Workday reads up to three pages for each of the first 12 distinct search terms per company. Workflow logs include page counts, returned postings, and a pagination stop reason. These limits prevent a single source from dominating the scan.

The Workday collector checks the verified Kyndryl and Palo Alto Networks boards. The previous ServiceNow board returned HTTP 422 and is disabled until a replacement is verified. Workday logs distinguish HTTP errors, request failures, and unexpected posting payloads from successful empty searches.

The weekly audit also lists postings that were rejected only by title scope and whose descriptions explicitly identify a target role. These postings are for manual review: they are not scored or sent as alerts.

## Updating

Use `/update` then `/update confirm` within 10 minutes to get the official releases link, or review [releases](https://github.com/alexandrepezzini/ai-job-radar-template/releases) directly. These commands do not update code, create pull requests, or run tests. Review the [changelog](CHANGELOG.md), update your private copy manually, and copy workflow files and matching scripts together. Preserve any customized cron values and run tests before enabling the updated workflows.

## Uninstall and delete data

Disable workflows, delete the private repository if it is no longer needed, and remove local clones, raw uploads, and generated files you no longer want. Revoke the fine-grained GitHub token; remove Actions secrets, delete or revoke the Telegram bot via BotFather, revoke the Gmail App Password and create a replacement only if needed, and revoke any Gemini key no longer in use. Delete chat messages and emails separately if appropriate.

Deleting `sanitized_resume.md` from the latest commit does not erase prior versions. If keeping the repository, follow GitHub's [guide to removing sensitive data with git-filter-repo](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository). History rewriting does not erase copies held in other clones, forks, or backups. Rotate exposed credentials first.

## Offline matching evaluation

The [evaluation kit](matching_evaluation/README.md) compares a frozen production baseline with one lexical scoring variant. It uses fictional profiles and local data, sends no alerts, and does not change the production formula.

See [SECURITY.md](SECURITY.md) for private vulnerability reporting and [CHANGELOG.md](CHANGELOG.md) for migration notes.
