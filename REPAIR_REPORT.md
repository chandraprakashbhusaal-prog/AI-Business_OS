# Repair report

## Implemented in this repair

- Added a responsive public landing page with explicit create-account/login links and product capabilities stated without claiming unimplemented publishing/analytics.
- Moved authenticated dashboard to `/app`; login now redirects there.
- Repaired Gmail send failure handling (removed unrelated upload error), added provider error classification and safe OAuth reconnect messages.
- Added email draft persistence, sending history, status transitions, provider message IDs, audit logging, and duplicate-attempt protection.
- Added role-aware email signature: CEO gets the company name; an authorized employee gets their name, directory position, and company name.
- Added CEO control to grant/revoke employee Gmail compose/send permission and enforced it in the backend.
- Routed AI email intent to a saved draft plus review CTA. Chat does not send without the existing explicit confirmation flow.
- Saved assistant-created content into Content Review as pending approval.
- Prevented generated-but-unapproved schedule rows from appearing as scheduled calendar entries.
- Added request IDs and a structured safe JSON response for unhandled API 500 errors.
- Added functionality, bug, database, API, workflow, repair, and test reports.

## Files changed

Backend: `backend/app.py`, `backend/database.py`.

Frontend: `frontend/landing_page.html`, `frontend/css/landing.css`, `frontend/index.html`, `frontend/css/dashboard.css`, `frontend/js/dashboard.js`, `frontend/js/auth.js`, and authentication-page brand links.

Tests: `tests/test_health.py`, `tests/test_intent_classifier.py`, `tests/test_email_workflow.py`.

Documentation: `FUNCTIONALITY_AUDIT.md`, `BUG_REPORT.md`, `DATABASE_AUDIT.md`, `API_AUDIT.md`, `WORKFLOW_AUDIT.md`, `REPAIR_REPORT.md`, and `TEST_RESULTS.md`.

## Database changes

The initializer now adds the Gmail feature seed and `gmail_email_history` table. It was not applied because the configured PostgreSQL endpoint was unavailable and no current database backup could be produced/verified.

## Limits

Mocked provider tests do not prove Gmail delivery. Live delivery requires PostgreSQL, OAuth scopes, Gmail API access, and a connected account. Social publishing APIs/workers and a full all-page redesign are still outside this repair slice.
