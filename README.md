# AI Job Radar — Open Template (Privacy by Design)

[![CI Security, SAST & Unit Tests](https://github.com/alexandrepezzini/ai-job-radar-template/actions/workflows/tests.yml/badge.svg)](https://github.com)
[![License: CC BY 4.0](https://img.shields.io/badge/License-CC_BY_4.0-lightgrey.svg)](https://creativecommons.org)

Serverless remote job discovery, ATS semantic matching (BM25-style overlap with bigrams), and career upskilling radar built with Python and GitHub Actions.

## Architecture & Privacy Flow

```mermaid
flowchart LR
    U[User Resume PDF] -->|Local Upload| W[Accessible Web Wizard WCAG 2.2 AA]
    W -->|PII Strip + Magic Bytes| S[sanitized_resume.md & user_profile.json]
    W -->|PyNaCl SealedBox| GH[(GitHub Private Repo & Secrets)]
    GH -->|Scheduled Cron / ChatOps| M[job_monitor.py + SSRF Guard]
    M -->|BM25 + Career Presets| N[Telegram / Gmail SMTP Digest]
    GH -->|Optional Gemini Key| A[weekly_audit.py + XML Sandboxing]
```

## Quick Start (5 Minutes)
1. Click **Use this template** → **Create a new repository** and select **Private** (enforced by our Fail-Closed Privacy Guard).
2. With Python 3.12 or later, clone your repository locally and launch the **Accessible Web Setup Wizard (`en-US` / `pt-BR` / `es-MX`)**:
   ```bash
   pip install -r requirements.txt && python web_setup.py
   ```
   *(Prefer the command line? Run `python setup_wizard.py` instead.)*
3. Upload your resume PDF (up to 15 pages and 5 MiB) and optional Growth/Achievements file, choose your career track, pick **Telegram** or **Gmail SMTP**, and click **Save & Test**.
4. Review the generated `sanitized_resume.md`, `user_profile.json`, and any workflow schedule changes. The wizard never commits or pushes them. Confirm your GitHub destination is private before publishing them yourself. Only opt in to an immediate workflow run if the profile is already published on your private repository's `main` branch; otherwise run the workflow manually after publishing.

### Optional GitHub secret provisioning

In GitHub, go to **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**. Use a short expiry, select only your private copy of this repository, and grant repository permissions **Secrets: Read and write**, **Actions: Read and write**, and **Metadata: Read**.

Enter the token at the CLI's hidden prompt or in the web wizard's optional password field. The wizard does not save it or reuse credentials from your keychain. If any secret write fails, the wizard names the failed secrets and does not dispatch workflows. Successful writes are not rolled back; check the reported results before retrying. Revoke the token when you no longer need it.

Leave the token blank for local setup only. To enable GitHub Actions in that case, add repository secrets under **Settings → Secrets and variables → Actions**: `TELEGRAM_TOKEN` and `TELEGRAM_CHAT_ID` for Telegram, or `GMAIL_USER` and `GMAIL_APP_PASSWORD` for email, plus `GEMINI_API_KEY` if using Gemini. Never put these values in a file you intend to publish.

### Résumé privacy and Gemini consent

- Keep raw résumé, Growth, and LinkedIn Connections exports in the ignored `uploads/` directory, especially plain-text and Markdown files. The wizard keeps raw Connections CSV bytes in memory and stores only company counts for referral alerts.
- Previewing roles in the web wizard does not write `sanitized_resume.md`. Review sanitized text before publishing it to a private repository or enabling Gemini. Automatic redaction is heuristic and can miss identifying details.
- Gemini is off by default. To enable it, opt in through setup and provide a key. An API key or an older profile setting does not count as consent. Saved consent enables sending sanitized profile text to Gemini for the audit and optimizer; the web preview asks separately for one-time consent.
- The generated `optimized_resume_suggestion.md` is ignored by Git. Seen-job history expires after 90 days; a job still advertised after that window can appear again. This retention applies to current state, not Git history.