# Test results

Updated: 2026-12-15.

## Passed

- `./.venv/bin/python -m unittest discover -s tests`: all 33 tests passed, including health, CSRF, classifier, mocked Gmail, migration-runner, mocked accounting, and employee-login tests.
- `./.venv/bin/python -m py_compile backend/app.py backend/local_ai_engine.py tests/test_email_workflow.py`: passed.
- `node --check frontend/js/dashboard.js`: passed.
- Gmail workflow tests verify server-resolved sender identity/signatures, disconnected/expired/missing-scope status, structured drafts, saved draft state, safe provider failures, and duplicate-send rejection using mocked database/provider boundaries.
- Source search confirms the specified generic Gmail OAuth warning is absent from the frontend.
- Synthetic Qwen checks for employer hiring, applicant outreach, and customer follow-up completed without sending email.
- Read-only PostgreSQL verification found migration versions `001` and `002`, all four Gmail/accounting migration tables, and 11 matching indexes.
- Restarted Flask with the employee-login changes and confirmed `/healthz` reports the database as available.
- Browser verification at a 471×780 viewport confirmed the mobile navigation opens, the Accounting page and profit-and-loss table load, and navigation closes after selection. The chart displayed eight account rows.
- Duplicate account creation was rejected with HTTP 409; an unbalanced journal entry was rejected with HTTP 400. Neither check posted a transaction. No JavaScript page errors occurred.
- Profit-and-loss CSV and PDF download endpoints returned HTTP 200; the PDF signature was valid.
- Employee account tests verify an email-based login ID, password hashing, directory-only creation, duplicate-account conflict handling, and rejection of mismatched or short passwords before database access.
- With the employee-list API mocked to return no records, browser checks confirmed the dialog starts at the top, its close X remains visible after scrolling, the X closes it, and password inputs become required only when login creation is enabled.
- Standard-library HTML parsing found 255 unique IDs in `frontend/index.html`, with no duplicates.

## Test type and scope

- Health, classifier, migration-runner, and accounting checks are unit tests. Accounting and Gmail workflow tests mock PostgreSQL/provider boundaries.
- Browser checks used the running local app and authenticated session. PostgreSQL verification queried schema metadata only; business rows were not inspected.
- Employee account creation was tested against a mocked PostgreSQL boundary; no employee account or credential was created in the live database.
- No account or journal entry was created during browser verification. Duplicate-account and unbalanced-entry checks exercised rejection paths only.
- Gmail browser attempts used synthetic API responses. The fresh browser page loaded the dashboard HTML and JavaScript asset but did not run dashboard initialization, so the Gmail UI status/draft/reload/edit/send flow could not be verified in-browser. No real Gmail data was requested and no email was sent.

## Not verified

- The tests do not prove live accounting persistence or cover every authenticated workflow.
- Gmail browser interaction and real OAuth configuration remain unverified; Gmail backend/API behavior is covered by mocked tests only.
- No real email, Gmail/OAuth provider operation, social-provider action, or post publish was performed.
- CRM, inventory, payroll, invoicing, payments, and other requested business domains remain incomplete.

## Continuation verification — 2026-12-16

- Full suite: 77 tests passed under `.venv/bin/python -m unittest discover -s tests -v`.
- Python syntax compilation passed for `backend/*.py` and `AI_ML_LAB/classification/*.py`.
- `node --check frontend/js/dashboard.js` passed after navigation search, group controls, and pinned-navigation changes.
- Runtime `/healthz` returned HTTP 200 with `status: ok`, database `ok`, and intent model `loaded`.
- Runtime `/` and `/login` both returned HTTP 200.
- Search verification found no LinkedIn references in active `backend/`, `frontend/`, `AI_ML_LAB/datasets/`, or `AI_ML_LAB/notebooks/` content. The remaining migration SQL reference is deliberately a purge command.

## Overview redesign — 2026-12-16

- `frontend/index.html` and `frontend/css/dashboard.css` received a scoped Overview-only redesign.
- Existing Overview data bindings and API calls were unchanged.
- 77/77 full-suite tests passed after implementation.
- JavaScript syntax check passed.
- Basic HTML parser check passed.
- Runtime `/healthz` and `/` returned HTTP 200; `/healthz` reported database `ok` and intent model `loaded`.

## Accounting redesign — 2026-12-16

- `frontend/index.html` and `frontend/css/dashboard.css` received a scoped Accounting-only redesign.
- Existing Accounting forms, ledger bindings, reports, CSV/PDF actions, and AI controls were unchanged.
- 77/77 full-suite tests passed after implementation.
- JavaScript syntax and basic HTML parsing passed.
- Runtime `/healthz` and `/` returned HTTP 200; `/healthz` reported database `ok` and intent model `loaded`.

## Media Studio redesign — 2026-12-16

- `frontend/index.html` and `frontend/css/dashboard.css` received a scoped Media Studio-only redesign.
- Existing project saving, image/video controls, export actions, and social-draft bindings were unchanged.
- 77/77 full-suite tests passed after implementation.
- JavaScript syntax and basic HTML parsing passed.
- Runtime `/healthz` and `/` returned HTTP 200; `/healthz` reported database `ok` and intent model `loaded`.

## Content Studio redesign — 2026-12-16

- `frontend/index.html` and `frontend/css/dashboard.css` received a scoped Content Studio-only redesign.
- Existing content form, platform selection, media upload, review, approval, and draft bindings were unchanged.
- 77/77 full-suite tests passed.
- JavaScript syntax and HTML parsing passed.
- `/healthz`, `/`, `/login`, and browser login rendering returned HTTP 200/success.

## Shared enterprise page system — 2026-12-16

- Added shared page, heading, panel, table, form, and mobile rules in `frontend/css/style.css`.
- 77/77 full-suite tests passed.
- Python compilation, JavaScript syntax, HTML parsing, PostgreSQL readiness, `/healthz`, `/`, and `/login` passed.
- The existing application process on port 5000 was preserved; no unnecessary restart or process termination was performed.

## Accounting and employee repair — 2026-12-16

- Fixed the Accounting async button `event.currentTarget` null error.
- Added migration `008_accounting_transactions.sql` and verified it in PostgreSQL `schema_migrations`.
- Added and focused-tested simple transaction classification and persistence routes.
- Added employee Office Chat and Leave Requests navigation.
- Added employee leave-cancellation route and UI.
- Changed direct employee publishing to the default for publish-authorized employees.
- 80/80 tests passed.
- Python, JavaScript, HTML, PostgreSQL, and live `/healthz` checks passed.

## Unified Media Studio and layout repair — 2026-12-16

- Replaced active dashboard styles with `frontend/css/app.css`.
- Removed separate Image Editor and Video Editor navigation entries.
- Browser verified a single Media Studio landing with two cards in the same desktop row.
- Browser verified sidebar hidden width `0px`, `display:none`, and main content width expansion.
- Browser verified sidebar reopened at `248px`.
- Browser uploaded a PNG and verified a real canvas, resize, watermark, and export/save to the media library.
- Browser uploaded a 2-second MP4 and verified FFmpeg preview and 1-second trim export.
- Browser split a 2-second MP4 into two real MP4 clips.
- Browser applied square aspect, subtitle text, and saved private MP4 output.
- Browser verified AI Assistant and Office Chat independent scroll containers.
- Browser verified page navigation resets window scroll to the top.
- Full suite remained 80/80 green after the implementation.

## Local poster generator — 2026-12-16

- Pillow `13.0.0` was already installed; no dependency installation was needed.
- 82/82 full-suite tests passed.
- Poster tests covered all five layouts and four supported aspect ratios.
- Browser generated validated poster copy using the local Qwen service.
- Browser rendered a real 1080×1080 PNG and saved it to PostgreSQL-backed media storage.
- Browser verified PNG download and editable text fields.
- Browser verified Accounting chart-of-accounts and journal-entry forms are removed.
- Browser verified Employee Activity status cards and a live employee directory.
- Gmail inbox remains externally blocked for an existing connection missing readonly scope; reconnect/consent is required.
