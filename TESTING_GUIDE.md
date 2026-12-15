# Testing and verification

## Existing state

The three original files in `AI_ML_LAB/tests/` are empty. Focused standard-library tests cover health behavior, classifier contracts, mocked Gmail workflows, and accounting route behavior. Accounting tests mock PostgreSQL and do not verify a live schema migration. There is still no broad integration suite. Syntax compilation is not a substitute for feature tests.

## Commands

- Python syntax: `.venv/bin/python -m compileall -q backend AI_ML_LAB`.
- JavaScript syntax: `node --check frontend/js/dashboard.js` and check each other frontend script after edits.
- Current focused tests: `.venv/bin/python -m unittest discover -s tests -v`.
- Optional pytest suites can be added later, but pytest is not currently a project dependency.
- Schema integration: start a disposable PostgreSQL instance, initialize, inspect tables, rerun initializer for idempotence, and test tenant isolation. Never point destructive tests at the user's live database.
- End-to-end: run PostgreSQL and Qwen, then exercise auth, AI chat, content save/approval/calendar, Gmail OAuth/send/read/reply, and role restrictions using test accounts/provider app roles.

Record the exact command, environment/services available, pass/fail count, and skipped external dependencies. Do not mark a provider or workflow verified based only on a mock or syntax check.
