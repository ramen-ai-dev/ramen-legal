# Security Policy

## Reporting a Security Issue

Please report security issues privately rather than opening a public GitHub issue or pull request.

- **GitHub Private Vulnerability Reporting:** Use the **Report a vulnerability** link under the repository's **Security** tab (`https://github.com/ramen-ai-dev/ramen-legal/security/advisories/new`).
- **Email:** `contact@ramenai.dev`

Include a clear description of the affected component, reproduction steps against a local instance, and any relevant version details. We aim to acknowledge reports within 2 business days.

## Supported Scope

- `ramen legal` API (`api/`), unified light-mode web UI (`web/`), Microsoft Word add-in (`word-addin/`), and Outlook pre-send add-in (`outlook-addin/`) on the `main` branch.
- Hosted deployment at `https://legal.ramenai.dev`.

## Privacy & Non-Advisory Guarantees

- `ramen legal` performs non-advisory pre-filing and pre-send safety checks and does not replace attorney judgment.
- Hosted and local deployments store zero raw privileged document text, email bodies, email subjects, or recipient addresses on disk.
- All credentials and API keys are read strictly from process environment variables with zero `.env` auto-loading.
