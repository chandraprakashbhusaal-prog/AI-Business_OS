# Changelog

## 2026-12-15 — Business OS audit and accounting foundation

- Added tenant-admin chart of accounts, balanced journal entry persistence, P&L reporting, CSV/PDF exports, and accounting audit events.
- Added tenant-aware accounting schema constraints and focused mocked API tests.
- Re-audited first-party project inventory and route references; updated project, API, database, test, and security notes with current verification limits.
- Removed the populated Google OAuth client secret from `.env.example`; provider-side rotation is still required.
- Verification: 18 application tests pass; Python/JavaScript syntax and dashboard HTML ID checks pass. Live PostgreSQL persistence, Qwen inference, provider OAuth, and browser workflows remain unverified.

## 2026-12-13 — Audit and diagnostics phase

- Backed up core app, database, AI engine, frontend, and matched v2 classifier artifacts to `/tmp/aibsm-phase1-backup`; excluded secrets and database contents.
- Added actual-state project, architecture, roadmap, status, and security documentation.
- Added TCP transport reachability for the configured local AI endpoint to `/healthz`, separately from database readiness. This reports network reachability only, not successful model inference.
- Added health and classifier contract tests using the Python standard library.
- Removed the fixed Fernet key from `.env.example`; new installations must generate their own key.
- No PostgreSQL data or trained model artifacts were modified.
- Verification: `unittest discover` passed 5 tests, including Gmail POST route/CSRF registration; Python compileall and JavaScript syntax checks passed. PostgreSQL and Qwen end-to-end verification was not available in this phase.

## Prior workspace changes — Gmail and calendar increment

- Added Gmail inbox listing, reply/send paths, tenant-scoped message persistence, expanded Gmail OAuth scopes, and AI compose UI.
- Added optional schedule time during content generation and calendar grouping. Social provider publishing remains unimplemented.
- Added a local starter response for the example Facebook views-growth goal; general generation still requires Qwen.
