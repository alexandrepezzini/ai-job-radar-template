# Security & Privacy Policy (Privacy by Design)

- **PII Sanitization (LGPD/GDPR):** Automatically strips emails, phone numbers, CPFs, ZIP codes, street addresses, and personal profile URLs before writing `sanitized_resume.md`.
- **Upload Hardening:** Enforces strict file extension allowlisting (`.pdf`, `.md`, `.txt`), `%PDF-` magic-byte verification, 5MB payload cap, and 15-page limit.
- **Prompt Injection Defense (OWASP LLM01):** Neutralizes injection patterns in both uploaded documents and scraped job postings, isolating external data inside `<untrusted_data>` XML delimiters.
- **Fail-Closed Privacy Guard:** Aborts setup and GitHub Actions execution immediately if a public repository is detected or private status cannot be verified.
- **DNS & IP-Level SSRF Protection:** Resolves target hostnames via `socket.getaddrinfo` + `ipaddress` to block loopback, link-local cloud metadata (`169.254.169.254`), and RFC1918 private networks, with redirect revalidation (`allow_redirects=False`).
- **Local CSRF & DNS Rebinding Protection:** Restricts the local setup server (`127.0.0.1:8765`) strictly to loopback `Host` headers.
- **Automated SAST & CI Verification:** Runs `ruff`, `bandit` SAST, and unit tests on every push and pull request.