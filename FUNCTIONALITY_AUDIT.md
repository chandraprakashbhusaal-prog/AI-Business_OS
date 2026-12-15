# Functionality audit

Audit date: 2026-12-13. This is a source-level audit plus the focused test results in `TEST_RESULTS.md`. The configured PostgreSQL server was unavailable during the audit, so no live table/data inspection or real persistence workflow could be verified.

| Feature | Root cause / current state | Files | Required test | Result |
|---|---|---|---|---|
| Public site entry | `/` previously served the authenticated dashboard shell; marketing/about content did not exist. Login returned to `/`. | `backend/app.py`, `frontend/landing_page.html`, `frontend/css/landing.css`, `frontend/js/auth.js` | Route contract and browser navigation | Implemented; route contract tested only through import/compile, browser/database verification blocked. |
| Gmail send error | Generic exception handler returned an unrelated upload error; provider errors were collapsed; no send-state row existed. | `backend/app.py`, `backend/database.py` | Mocked provider success, missing connection, duplicate send; real Gmail | Mocked tests pass; real Gmail blocked by unavailable DB/provider authorization. |
| Business/employee signature | No server-side signature policy used workspace company or employee position. | `backend/app.py`, Gmail compose UI | CEO and employee signature tests | Implemented and tested with mocked profile data. |
| Employee email access | Send route was CEO-only and feature-permission rows had no Gmail grant UI or enforcement. | `backend/app.py`, `backend/database.py`, `frontend/index.html`, `frontend/js/dashboard.js` | CEO grant/revoke and employee authorization against PostgreSQL | Code implemented; database test blocked. |
| AI email action | Assistant SEND_EMAIL intent generated text but did not persist a draft or route to review. | `backend/app.py`, `frontend/js/dashboard.js` | Mock Qwen + DB; verify draft and review CTA | Code implemented; not yet covered end-to-end. |
| AI content action | Assistant content generation saved only chat text, not a Content Review record. | `backend/app.py` | Mock Qwen + DB; verify pending review | Code implemented; not yet covered end-to-end. |
| Calendar lifecycle | Generated content with a date could be listed before approval; social publishing provider worker does not exist. | `backend/app.py`, `frontend/js/dashboard.js` | status transition tests + real provider | Calendar visibility corrected in code; actual publishing remains not implemented. |
| Qwen generation | Local model is a separate service; no live endpoint was available to verify generation. | `backend/local_ai_engine.py`, `.env.example` | Model health and invalid response integration tests | Transport diagnostic exists; inference not verified. |
| Database state | Schema is additive in `backend/database.py`; live PostgreSQL was unreachable, and no current database backup could be created/verified. | `backend/database.py` | Live schema inspect, backup, migration, persistence | Blocked; no database migration was run. |

No business metrics or provider successes were invented in this audit.
