# Security policy

## Supported versions

| Version | Security maintenance |
| --- | --- |
| 3.0.x | Supported after the release is published. |
| 2.x and earlier | Unsupported. Upgrade to the latest supported release. |

## Report a vulnerability privately

Use [GitHub private vulnerability reporting](https://github.com/alexandrepezzini/ai-job-radar-template/security/advisories/new). The repository owner must enable **Private vulnerability reporting** in the upstream repository's security settings before release. If the private form is unavailable, contact the maintainer privately to request a secure reporting channel. Do not file a public issue or post secrets, real résumés, customer data, or sensitive logs. Provide the affected version, impact, and enough context to investigate safely using redacted or synthetic data.

The maintainer aims to acknowledge reports within **7 days** and complete initial triage within **14 days**. Please coordinate disclosure with the maintainer while a fix is being prepared.

## Scope

In scope: security defects in the local setup wizards, GitHub Actions workflows and state persistence, Telegram authorization and commands, résumé and profile handling, and how the radar validates outbound requests and handles third-party responses. Issues in GitHub, Telegram, Gmail, Gemini, LinkedIn, or a job board itself belong with that provider unless radar code causes or exposes the issue. Do not test against private copies or third-party services without authorization.

## Security controls and limits

- **Private repository verification:** The Actions guard fails closed if GitHub does not confirm the repository is private. Without a verified fine-grained token, the wizard does not write GitHub secrets or dispatch workflows. The wizard never saves the token; all requested secret writes must succeed before it dispatches a workflow.
- **Local wizard:** The server binds to loopback, validates the Host and request origin, and requires a per-run token for access. Keep the setup URL private and shut down the server after setup.
- **Uploads:** Supported document types are PDF, Markdown, and plain text, with a 5 MiB limit per document. PDFs require the correct file signature and are limited to 15 pages for résumés or 40 pages for Growth documents. A subprocess enforces a 10-second parsing limit and a 512 KiB extracted text limit. Linux also applies an address-space cap.
- **Data handling:** Redaction removes common direct identifiers. The result is still personal data, and automatic redaction can miss details. Keep raw uploads and the generated draft out of Git. Git retains prior versions even after the current file changes.
- **Gemini:** Off by default. Sanitizing external text and validating structured role proposals reduces prompt-injection risk; it does not eliminate it. The audit cannot directly rewrite role preferences. Only an authorized Telegram command can approve queued roles.
- **Outbound ATS traffic:** The guarded HTTPS client checks DNS results before connecting, preserves TLS hostname verification, and revalidates permitted redirects without forwarding sensitive credentials across origins.
- **Checks:** CI runs unit tests and coverage, Ruff, mypy, Bandit at medium severity and above, pip-audit, zizmor, Gitleaks, and an isolated browser accessibility test. These checks do not replace review or guarantee the absence of vulnerabilities.
