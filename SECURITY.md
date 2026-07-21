# Security Policy

## Supported Versions

This SDK is currently pre-release. Security fixes apply to the latest source version in this repository.

## Reporting A Vulnerability

Report suspected security issues privately to the repository owner or OpenBox security contact. Do not include API keys, private keys, OAuth tokens, connected account IDs, or customer data in public issues.

## Secret Handling

- Keep `.env` local.
- Do not commit `OPENBOX_API_KEY`, `OPENBOX_AGENT_PRIVATE_KEY`, or `COMPOSIO_API_KEY`.
- `.gitignore` excludes `.env` by default.
