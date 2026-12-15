# Implementation roadmap

This roadmap is phased so current accounts, model artifacts, and PostgreSQL data remain usable.

## Phase 1 — Audit and safety baseline (completed 2026-12-15)

- Snapshot core source and matched model artifacts outside the project; exclude secrets and live data.
- Document actual capabilities, gaps, data boundaries, and verification limits.
- Add AI transport diagnostics to the existing health response.
- Add a real test harness for health behavior and continue with API contract tests.
- Refresh the source inventory and static frontend/API route comparison; redact the populated OAuth credential found in `.env.example`.
- Confirmed credential rotation, live PostgreSQL, Qwen inference, provider workflows, and browser validation remain external/unverified.

## Phase 2 — Reliability and security boundaries

- Add tests for authorization, tenant isolation, CSRF, AI failure modes, and calendar/Gmail API contracts.
- Replace repeated permission patterns with shared decorators/service functions where compatibility permits.
- Add structured request/error context without logging secrets, OAuth codes, or message bodies.
- Add explicit migration version tracking while preserving the current additive initializer.

## Phase 3 — Usable design system

- Audit every existing page and responsive breakpoint.
- Introduce tokens and reusable components in existing HTML/CSS/JS before considering a frontend framework.
- Redesign navigation, forms, tables, empty/loading/error states, keyboard access, and mobile layouts.
- Verify navigation and forms with browser automation once the local app/database can run.

## Phase 4 — Existing workflow completion

- Finish CEO-managed feature permissions and enforce each permission server-side.
- Complete Gmail message sync and thread-safe reply behavior, with explicit OAuth scope diagnostics and tenant-safe message persistence.
- Finish content-to-calendar lifecycle and implement provider publishing only where app review/scopes permit; otherwise keep scheduled records clearly labeled as non-publishing.
- Improve AI errors and graceful fallback without pretending a classifier is a generative model.

## Phase 5 — Business modules, one bounded module at a time

Prioritize CRM and support workflows, then projects, finance, sales, inventory, documents, and HR. Define schema, permissions, real source metrics, audit events, APIs, UI, and tests for each module before adding another. Payment processing, accounting/tax advice, and employee surveillance are explicitly out of scope without appropriate providers and controls.

## Phase 6 — AI/ML and knowledge

- Build a model registry/metadata report and robust external evaluation examples before training changes.
- Add opt-in, reviewable feedback capture; do not silently train on private chat messages.
- Add tenant-scoped knowledge retrieval only after document access controls and deletion/retention behavior are tested.
- Measure latency, memory, class-wise metrics, and Qwen response validity on this machine.

## Phase 7 — Operations and documentation

- Add pagination, backups/restore guidance, health checks, observability, and worker monitoring.
- Run PostgreSQL-backed end-to-end tests, UI checks, and integration tests against provider test accounts.
- Publish only claims supported by those test results and connected APIs.

## Exit rule

Do not claim a phase complete when it only has mock UI or a schema row. Each feature needs backend authorization, persistent data, a usable interface, failure behavior, and tests appropriate to the feature.
