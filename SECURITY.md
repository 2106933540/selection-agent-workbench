# Security

This repository is a portfolio / internal-pilot project. It is not a hosted production service.

## Reporting

After this repository is published on GitHub, report vulnerabilities using the repository's private **Security → Report a vulnerability** advisory. Do not open a public issue for an unpatched secret leak or authorization bypass.

## Intentionally public demo material

- The local demo accounts and passwords in `app/auth.py` are public fixtures for the local-only demo. They must never be reused for a real deployment.
- `ENVIRONMENT=production` turns on startup guards that reject demo accounts, `AUTH_DISABLED=1`, local auth mode and weak/default secrets.
- Real model keys, `AUTH_SECRET`, `AUTH_PROXY_SECRET`, integration tokens and local databases are not committed. Only `.env.example` is tracked.

## Before using real company data

- Put production behind an OIDC/SSO identity gateway and use PostgreSQL and shared persistent storage.
- Review dataset retention and privacy requirements. The built-in redaction is pattern-based and is not a complete DLP or anonymization system.
- Configure outbound connectors only for an approved environment. Publishing/syncing is permission-gated and approval-gated; it is not enabled by default.
- Use a secret manager for API keys and rotate any key that has ever been pasted into a local `.env` or chat.

See `docs/GOLIVE_RUNBOOK.md` for deployment checks and `docs/LIMITATIONS.md` for capability boundaries.
