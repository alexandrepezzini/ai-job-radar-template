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
3. Upload your LinkedIn/Resume PDF (plus optional Growth/Achievements file), choose your **Career Track Preset** (`Tech Support / SRE`, `Software Engineering`, `Cybersecurity`, or `General Remote`), pick **Telegram** or **Gmail SMTP**, and click **Save & Test**.