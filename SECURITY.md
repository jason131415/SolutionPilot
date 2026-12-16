# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in **SolutionPilot**, please **do not** disclose it in a public GitHub issue.

Instead, please report it privately via **GitHub Security Advisories** ("Security" → "Advisories" → "Report a vulnerability" in this repository). Include:
- A clear description of the vulnerability and potential impact;
- Steps to reproduce or a minimal proof of concept;
- Suggested remediation if you have one.

We will acknowledge your report promptly and work on a fix before public disclosure.

## Security Best Practices for Self-Hosting

- Always set a strong random `SECRET_KEY` (at least 32 characters) in `.env` before deploying.
- Never expose PostgreSQL (`5432`) or unauthenticated internal ports directly to the public internet.
- Review [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) and [`docs/GO-LIVE-CHECKLIST.md`](docs/GO-LIVE-CHECKLIST.md) before exposing an instance to external users.
