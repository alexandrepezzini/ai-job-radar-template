# Security policy

## Supported versions

| Version | Security maintenance |
| --- | --- |
| Upstream default branch | Currently maintained. |
| 3.0.x | Supported. [v3.0.0 was published on 2026-12-08 UTC](https://github.com/alexandrepezzini/ai-job-radar-template/releases/tag/v3.0.0). |
| 2.x and earlier | Unsupported. |

This policy describes the current code. See the [tagged security policy](https://github.com/alexandrepezzini/ai-job-radar-template/blob/v3.0.0/SECURITY.md) for the controls documented at the time of the release, and the [changelog](CHANGELOG.md) for post-tag changes.

## Report a vulnerability privately

[GitHub private vulnerability reporting](https://github.com/alexandrepezzini/ai-job-radar-template/security/advisories/new) is enabled on the upstream template repository. If the private form is unavailable, contact the maintainer privately to request a secure reporting channel. Do not file a public issue or post secrets, real résumés, customer data, or sensitive logs. Provide the affected version or commit, impact, and enough context to investigate safely using redacted or synthetic data.

The maintainer aims to acknowledge reports within **7 days** and complete initial triage within **14 days**. Please coordinate disclosure with the maintainer while a fix is being prepared.

## Dependency monitoring

- Enable Dependency Graph, Dependabot alerts, and Dependabot security updates in repository settings, and enable GitHub Actions failure notifications. Repeat these settings on private copies you maintain.
- The **Daily dependency advisory audit** checks `requirements.lock` with pip-audit and exact vendored npm versions against [OSV](https://osv.dev/). It runs daily on the default branch and on manual request. It uses no repository secrets, does not alter files, and does not run the job monitor. The run fails both for reported advisories and for an incomplete scan; inspect the logs to distinguish the two. The OSV request contains only public package names and versions, plus service-issued pagination cursors.
- When replacing or adding a vendored bundle, update `scripts/vendored_dependencies.json` along with the upstream artifact and checksum documentation. The daily scan does not cover every runner component or advisory database; keep Dependabot enabled for recognized packages and GitHub Actions. Apply updates to private copies separately.

## Scope

In scope: security defects in the local setup wizards, GitHub Actions workflows and state persistence, Telegram authorization and commands, résumé and profile handling, and how the radar validates outbound requests and handles third-party responses. Issues in GitHub, Telegram, Gmail, Gemini, LinkedIn, or a job board itself belong with that provider unless radar code causes or exposes the issue. Do not test against private copies or third-party services without authorization.

## Security controls and limits

- **Private repository verification:** The Actions guard fails closed if GitHub does not confirm the repository is private. Without a verified fine-grained token, the wizard does not write GitHub secrets, publish profile files, or dispatch workflows. The CLI can provision secrets and optionally dispatch workflows, but it does not publish profile files. Web publication commits only `user_profile.json` and `sanitized_resume.md` together after you verify and confirm the private repository and default branch. Save and review both files locally first. The wizard never saves the token or publishes workflow YAML. An immediate web wizard dispatch requires successful secret writes and confirmed profile publication.
- **Browser profile builder:** The GitHub Pages builder reads original documents in the browser and does not call Gemini. Optional publication sends only the reviewed JSON and Markdown directly to the GitHub REST API after private destination verification and explicit consent. The repository-scoped token is kept in memory, the input clears on submission, and the published files remain in Git history. Local downloads require no credentials. Its bundled PDF parser runs in a worker with a 10-second deadline and rejects files over the size, page, or extracted-text limits. This is separate from the local Python wizard and does not provide the Linux process memory cap. Review the exported files before sharing and upload them only to your own private repository.
- **Browser notification setup:** After verified private publication and separate consent, the builder encrypts the selected channel's two credentials with libsodium and the repository's Actions public key before sending them to GitHub. Gmail credentials are for sending only. A partial write may change one secret and blocks the optional first scan. That scan requires its own click and a freshly verified private destination and published revision; GitHub acceptance does not confirm completion or delivery. The profile page allows same-origin WebAssembly for libsodium, not JavaScript `unsafe-eval`.
- **Local wizard:** The server binds to loopback, validates the Host and request origin, and requires a per-run token for access. Keep the setup URL private and shut down the server after setup.
- **Document uploads:** The limit is 5 MiB per résumé or Growth document. PDF résumés are limited to 15 pages; Growth PDFs are limited to 40 pages, and Growth also accepts Markdown and plain text. PDFs require the correct file signature. A subprocess enforces a 10-second parsing limit and a 512 KiB cap on extracted UTF-8 bytes per PDF before sanitization. Linux also applies an address-space cap. Each newly uploaded résumé or Growth document is capped at 60,000 sanitized characters.
- **Web requests and Connections CSV:** The web wizard caps the entire request body at 16 MiB, including multipart overhead. The optional LinkedIn `Connections.csv` has a separate 10 MiB file limit and counts toward the 16 MiB web request limit.
- **Data handling:** Redaction removes common direct identifiers. The result is still personal data, and automatic redaction can miss details. Keep raw uploads and the generated draft out of Git. Publishing `user_profile.json` and `sanitized_resume.md` makes both files visible to people with access to the private repository, including through Git history after a file changes or is deleted. The weekly workflow also commits the full `weekly_audit_report.md` on a successful state write; its history may include posting links and profile-derived skill evidence. Keep reports private and do not attach unredacted copies to vulnerability reports. The Telegram audit summary is not the full report.
- **Gemini:** Off by default. Sanitizing external text and validating structured role proposals reduces prompt-injection risk; it does not eliminate it. The audit cannot directly rewrite role preferences. Only an authorized Telegram command can approve queued roles.
- **Outbound ATS traffic:** The guarded HTTPS client checks DNS results before connecting, preserves TLS hostname verification, and revalidates permitted redirects without forwarding sensitive credentials across origins.
- **Checks:** CI runs network-isolated unit tests and coverage, Ruff, mypy, Bandit at all severities, pip-audit, zizmor, Gitleaks, and a separate browser accessibility test. These checks do not replace review or guarantee the absence of vulnerabilities.
