# Development Progress Log — AI Business OS (AIBSM)

## Phase 1: Complete Project Audit & Architecture Report
- **What was checked:** Recursively inventoried all files under `backend/`, `frontend/`, `database/migrations/`, `AI_ML_LAB/`, `tests/`, and root docs; checked live PostgreSQL tables/migrations, running `llama` service (`127.0.0.1:9931`), Python virtual environments (`.venv` vs `backend/.venv`), and ran baseline `unittest` suite.
- **Key findings:** 60/61 tests pass under `.venv/bin/python` (1 failing test in `test_employee_management.py`); `backend/.venv` is missing dependencies; LinkedIn still present across stack; Instagram missing `instagram_business_content_publish` scope, container polling, Reels support, and token refresh; employee content permissions and approval flow are bypassed; `index.html` has an extra `</section>` at line 1613; `AI_ML_LAB` needs real multi-task ML models and clean datasets without LinkedIn.
- **Files modified:** `PROJECT_AUDIT.md`

## Phase 2: Backup & Critical Problem Identification
- **What was done:** Created non-destructive PostgreSQL dump `backups/pre_audit_rebuild_20261215_194859.dump` (185,635 bytes), created `.gitignore` excluding secrets/venvs/dumps/uploads, initialized Git baseline checkpoint, and created `DEVELOPMENT_PROGRESS.md` and `KNOWN_ISSUES.md`.
- **Files modified:** `.gitignore`, `DEVELOPMENT_PROGRESS.md`, `KNOWN_ISSUES.md`, `PROJECT_AUDIT.md`
- **Database changes:** None (read-only inspection + `pg_dump` backup only).
- **Tests performed:** Baseline `.venv/bin/python -m unittest discover -s tests -v` -> 60 passed, 1 failed (`test_existing_employee_login_must_be_linked_without_creating_a_new_one`).

## Phase 3: Remove LinkedIn Completely
- **What was wrong:** LinkedIn OAuth routes, callbacks, UI cards, checkboxes, platform selectors, AI instructions, DB check constraint, and `.env` variables were present throughout the codebase.
- **What changed:** Removed all LinkedIn OAuth/callback/disconnect/platform-list code in `backend/app.py`, `backend/local_ai_engine.py`, `backend/database.py`, `frontend/index.html`, `frontend/js/dashboard.js`, `frontend/css/style.css`, `.env.example`, `backend/.env`, `README.md`, and `API_DOCUMENTATION.md`. Added migration `database/migrations/006_remove_linkedin_connections.sql` to purge any LinkedIn-only records and restrict `provider_connections` check constraint to `('google', 'meta', 'instagram', 'tiktok')`.
- **Database changes:** Applied migration `006_remove_linkedin_connections.sql` via `backend/database.py`.
- **Tests performed:** Python compilation (`py_compile`), JS syntax check (`node --check`), and grep verification across `backend/`, `frontend/`, `.env*`, `README.md`, `API_DOCUMENTATION.md` (zero remaining active references).

## Phase 4: Fix Instagram and Preserve Facebook (continued in this session)

- **What was wrong:** The existing Instagram implementation was incomplete in the prior baseline: no publish-scope validation, no token refresh/expiry handling, no Reels container polling, and calendar publishing did not use the Instagram flow. LinkedIn had already been removed in Phase 3.
- **What changed:** Verified and hardened `backend/social_publishing.py` and `backend/app.py`: Instagram Login (not Facebook Login) flow, redirect URI/scope handling, long-lived token expiry and refresh, `instagram_business_content_publish` enforcement, image conversion to JPEG, Reels container creation/status polling, media publishing, per-platform error codes, and safe failure when Meta is unavailable. Facebook remains on the Meta Graph flow with its own page/account resolution. Calendar posts now use the same Instagram publisher.
- **Database changes:** None in this step. `social_accounts.status` may be updated to `expired` by the runtime when a token is expired.
- **Tests performed:** Added `tests/test_instagram_integration.py` with 5 tests: missing publish scope rejected, expiring token refreshed and persisted, expired token rejected, Reels video container/poll/publish flow, and mixed image/video rejection. All pass. Full suite: 77 tests OK. Live Meta OAuth/publish calls were not performed because no provider credentials/public HTTPS tunnel were configured.

## Phase 5: Employee Content Publishing and Permissions

- **What was wrong:** `POST /api/employees` inserted a new `users` row even when an active employee login already existed (the baseline failing test). Employees had no content create/edit/publish/approval permission model, submission bypassed approval, calendar publishing bypassed permissions, approval only created queued jobs without publishing, and the scheduler held a database transaction across external HTTP calls.
- **What changed:**
  - Fixed account linking: when an active login exists, the existing user is reactivated/password-updated instead of duplicated; a permission row is created for the employee.
  - Added migration `007_employee_content_permissions.sql`: `employee_content_permissions` (create/edit/publish/approve, require-approval, assigned social platforms/accounts), defaults for existing employees, and a `partially_published` draft status.
  - Added backend helpers and enforcement: permission loading, assigned-platform filtering, per-platform publishing helper, approval-request creation on submission, immediate publishing on approval with per-platform results, and self-approval prevention. Calendar posting now requires an active employee with publish permission and rejects approval-required employees with instructions to use Content Studio.
  - Rewrote the scheduled publisher to use per-post short transactions, an advisory-lock leader (avoids duplicate publishing across workers), and no external HTTP call while holding row locks.
  - Added `PATCH /api/employees/<id>/permissions/content` with validation that assigned Facebook/Instagram/TikTok accounts belong to the tenant.
- **Database changes:** Applied migration `007_employee_content_permissions.sql` non-destructively; added default permission rows for existing employees. No tables were dropped and no data was reset.
- **Frontend:** Added an employee content-permissions dialog (create/edit/publish/approval/approve, platform assignment), badges in the employee table, and per-platform publish result messaging in Content Studio and the Media Studio draft flow. Replaced browser alerts with toast notifications and a custom confirmation/prompt dialog across key flows.
- **Tests performed:** Added `tests/test_employee_content_permissions.py` (4 tests): permission update, submission for approval queues jobs without publishing, approval returns per-platform results and updates the draft to `partially_published`, and the publishing helper reports one published plus one failed platform. Added Instagram tests (5) and ML/integration tests (5). Full suite: 77 tests OK. `py_compile` and `node --check` pass. The app was restarted and `/healthz` returned OK.

## Phase 6/11: Backend, Scheduler, and Verification

- **What was wrong:** The scheduler used one long-lived transaction across multiple provider HTTP calls and only started under `python app.py`; approval left jobs queued but unpublished.
- **What changed:** Added per-post `publish_scheduled_post` transactions, an advisory-lock leader loop, a before-request scheduler start guarded by `TESTING`/`APP_DISABLE_SCHEDULER`, and immediate publishing on approval. Refactored platform publishing into shared helpers with cursor passing and normalized error codes.
- **Database changes:** Migration 007 only; no reset/drop.
- **Tests performed:** Full suite 77 tests OK; `py_compile` for Python, `node --check` for JavaScript, `/healthz` smoke test after restart, and live route/health checks (`/`, `/login`). External provider OAuth/publish tests were not run without credentials.

## Phase 7: AI/ML Audit and Training Toolkit

- **What was wrong:** The project had a trained intent model and local Qwen generation, but no reusable training/evaluation harness for content category, comment classification, security classification, or candidate matching. Deployment used keyword/rule fallbacks for CV screening and security inspection, and no model-integrity/availability reporting existed.
- **What changed:** Added `AI_ML_LAB/classification/ml_toolkit.py` and `train_classifier.py` with labeled-data validation, deduplication, stratified 70/15/15 splits, class-minimum checks, TF-IDF + balanced logistic regression, validation/test precision/recall/F1, confusion matrices, majority-class baselines, dataset SHA-256, timestamped model/metadata versioning, and explicit failure without creating a model. Added `backend/ml_task_models.py` to load timestamped bundles with an explicit `available:false/fallback` response when no model exists. Integrated optional comment and security-event classification into `backend/local_ai_engine.py` while keeping rule-based screening. Documented the 18-task map, dataset contracts, leakage/imbalance/evaluation rules, and the fact that only the intent model is currently trained.
- **Database changes:** None.
- **Tests performed:** Added `tests/test_ml_toolkit.py` (3) and `tests/test_ml_integration.py` (2) using synthetic labeled data to verify the harness and optional backend loading. Full suite: 77 tests OK. The stored intent evaluation remains 100% on the curated near-template set with low mean confidence; this is not presented as general accuracy. No models were trained for tasks lacking real labeled data.

## Phase 8: Unified Media Studio Additions

- **What was wrong:** The image editor supported adjustments, crop, rotate/flip, overlay text, background/background removal, and export, but had no shapes or preset filters. The video panel only supported trim.
- **What changed:** Added image filter presets (none/grayscale/sepia/vivid/noir/blur) and up to 20 rectangle/circle shapes with percentage positioning/color, all included in canvas exports and project save state. Backend `validate_editor_state` now allows and validates `filter_preset` and `shapes` (20-item limit, hex colors, numeric ranges).
- **Not implemented:** Video split, subtitles, background music, transitions, and clip arrangement are not implemented; the video panel remains trim/export only. These are explicitly listed in `KNOWN_ISSUES.md` rather than exposed as fake controls.
- **Database changes:** None (edit state is JSON in `media_editor_projects`).
- **Tests performed:** Added editor validation tests (filter preset/shapes accepted; invalid properties/filter rejected). Full suite: 77 tests OK.

## Phase 9: UI/UX Improvements

- **What was wrong:** The app used browser `alert/confirm/prompt` for key actions and had no toast system; the employee management UI could not edit content permissions; content publish messages were generic and did not show per-platform outcomes.
- **What changed:** Added a toast container and a custom accessible confirmation/prompt dialog, replaced key alert/confirm/prompt flows, added employee permissions UI with badges and an edit-access dialog, and updated Content Studio/Media Studio submit handlers to report published/scheduled/awaiting-approval/failed platforms separately. Added styles for permission controls, badges, toasts, and dialogs.
- **Remaining limitation:** This is a design-system and workflow improvement across the existing pages, not a verified individual redesign of every one of the 14 pages. The original layout, navigation, and page-specific styling remain in place; a full page-by-page visual audit/redesign is still outstanding.
- **Database changes:** None.
- **Tests performed:** JavaScript syntax check and full Python test suite. Browser UI automated tests were not run.

## Phase 10: Additional Features

- Audit log, notifications, content version history (via saved media projects), employee activity (existing employee management/task pages), account health messaging, and scheduled-publish failure notifications were already present or are now exercised by the new publishing/approval flows. No unnecessary new external integrations were added.
- **Remaining:** Global command palette, advanced search, automated reporting, data export/backup UI, and connection-health monitoring were not fully implemented and remain candidates for a future phase.

## Phase 11: Final Verification (this session)

- Python: `py_compile` passes for modified backend/AI files.
- JavaScript: `node --check` passes for `dashboard.js`.
- Tests: `77` tests pass (`unittest discover -s tests`).
- Database: migration 007 applied; schema contains `employee_content_permissions` and default rows; no reset/drop.
- Runtime: app restarted; `/healthz` returns `status: ok` with database OK and intent model loaded; `/` and `/login` return 200.
- External APIs: live Facebook/Instagram/TikTok/Google OAuth and publishing were not tested because credentials and a public HTTPS tunnel were unavailable. Do not claim those integration tests passed.
- Backup: a new non-destructive custom-format PostgreSQL dump was created at `backups/pre_phase5_20261216_<timestamp>.dump` (189,384 bytes) before the additive schema change. The earlier pre-audit and pre-migration 005 dumps remain.
- Runtime: the Flask app is running on `127.0.0.1:5000` with the updated code; `/healthz` returns OK.

## Phase 12: Navigation and LinkedIn Dataset Cleanup

- Added searchable navigation with `/` keyboard focus, expandable/collapsible navigation groups, persistent expanded-state preferences, pinned/favorite modules, and compact-mode tooltips.
- Added a dedicated navigation search control and pinned-navigation styling to the existing enterprise sidebar.
- Removed LinkedIn-labelled rows from raw and processed ML datasets and removed the LinkedIn notebook token. Active backend/frontend and ML dataset searches now return no LinkedIn references; the migration remains as an intentional database purge.
- Restarted the Flask app with the scheduler disabled for smoke testing and confirmed `/healthz`, `/`, and `/login` return HTTP 200.

## Phase 13: Incremental Development Handoff

### Completed tasks
- Preserved two implementation checkpoints:
  - `947094f` — baseline checkpoint before the Phase 3-11 audit rebuild.
  - `d6a464b` — partial implementation checkpoint.
  - `77430af` — navigation redesign continuation and LinkedIn dataset cleanup.
- Stopped the temporary Flask smoke-test process started for HTTP verification.
- Confirmed PostgreSQL is accepting connections on `/var/run/postgresql:5432`.
- Confirmed no Flask application process is currently running.
- Confirmed the tracked Git worktree has no uncommitted modifications.
- `.kilo/` remains untracked and was not modified or discarded.

### Files modified in completed continuation work
- `frontend/index.html`
- `frontend/css/style.css`
- `frontend/js/dashboard.js`
- `AI_ML_LAB/datasets/processed/cleaned_intents.csv`
- `AI_ML_LAB/datasets/raw/analytics_batch_01.csv`
- `AI_ML_LAB/datasets/raw/model.csv`
- `AI_ML_LAB/datasets/raw/model_v2.csv`
- `AI_ML_LAB/notebooks/03_feature_engineering.ipynb`
- `DEVELOPMENT_PROGRESS.md`
- `KNOWN_ISSUES.md`
- `TEST_RESULTS.md`

### Features implemented
- LinkedIn removal from active ML datasets and notebook content.
- Searchable navigation with `/` keyboard focus.
- Persistent expandable/collapsible navigation groups.
- Pinned/favorite navigation modules.
- Persistent compact-sidebar preference.
- Compact navigation tooltips and improved active states.

### Tests passed
- Full suite: 77/77 tests passed under `.venv/bin/python -m unittest discover -s tests -v`.
- Python syntax compilation passed for `backend/*.py` and `AI_ML_LAB/classification/*.py`.
- `node --check frontend/js/dashboard.js` passed.
- Runtime smoke checks previously passed for `/healthz`, `/`, and `/login`.
- PostgreSQL readiness check passed.

### Tests failed
- None in the latest full 77-test run.

### Current task and exact stopping point
- Incremental development mode started.
- No file-writing or database migration operation was left incomplete.
- Temporary smoke-test server was stopped safely.
- Final continuation changes were committed in `77430af`.
- Exact stopping point: completed the navigation and LinkedIn cleanup feature and handed off for page-by-page redesign.

### Remaining tasks
- Continue the visual redesign one application page at a time using the shared design system.
- Reverify live Facebook, Instagram, TikTok, and Gmail OAuth/publishing only when credentials and public HTTPS callbacks are available.
- Implement real UI/browser coverage for authenticated workflows.
- Complete unimplemented accounting, CRM, inventory, payroll, invoicing, and reporting areas only after the highest-priority active feature is stable.

### Single next task
- Redesign the **Overview** dashboard page first as the shared visual-system reference, then verify its desktop/mobile rendering and existing overview API behavior.

## Phase 14: Overview Page Redesign

### Completed task
- Redesigned the tenant/employee Overview page within the existing application markup.
- Added a dedicated `overview-page` scope so the redesign does not alter unrelated pages.
- Improved heading hierarchy, metric-card accents, social-account layout, analytics panel layout, empty-state presentation, and responsive behavior.
- Preserved existing Overview IDs and JavaScript data bindings; no overview API behavior was changed.

### Files modified
- `frontend/index.html`
- `frontend/css/dashboard.css`
- `DEVELOPMENT_PROGRESS.md`

### Tests passed
- 77/77 Python tests passed after the redesign.
- `node --check frontend/js/dashboard.js` passed.
- Basic HTML parsing passed.
- Runtime `/healthz` returned HTTP 200 with database `ok` and intent model `loaded`.
- Runtime `/` returned HTTP 200.

### Tests failed
- None.

### Current stopping point
- Overview page redesign is complete and regression-tested.
- The temporary runtime smoke-test server was stopped after verification.
- PostgreSQL remains accepting connections.

### Next incremental task
- Choose exactly one subsequent page, starting with **Accounting** or **Media Studio**, only after the current Overview checkpoint is committed.

## Phase 15: Accounting Page Redesign

### Completed task
- Redesigned the Accounting page with a scoped `accounting-page` class.
- Improved two-column ledger/forms layout, journal-entry controls, report-toolbar layout, chart sizing, AI analysis panel, and mobile stacking.
- Preserved all existing Accounting IDs, forms, API calls, CSV/PDF links, and journal-entry behavior.

### Files modified
- `frontend/index.html`
- `frontend/css/dashboard.css`
- `DEVELOPMENT_PROGRESS.md`

### Tests passed
- 77/77 Python tests passed after the redesign.
- `node --check frontend/js/dashboard.js` passed.
- Basic HTML parsing passed.
- Runtime `/healthz` returned HTTP 200 with database `ok` and intent model `loaded`.
- Runtime `/` returned HTTP 200.

### Tests failed
- None.

### Current stopping point
- Accounting page redesign is complete and regression-tested.
- The temporary runtime smoke-test server was stopped after verification.
- PostgreSQL remains accepting connections.

### Next incremental task
- Redesign exactly one remaining page after this Accounting checkpoint is committed. No retraining or full-project rescan will be performed.

## Phase 16: Media Studio Page Redesign

### Completed task
- Redesigned the Media Studio page with a scoped `media-editor-page` class.
- Improved the project toolbar, editor mode tabs, canvas workspace, control panel, social-draft panel, and responsive mobile layout.
- Preserved existing Media Studio IDs, image/video editor JavaScript, project saving, export, and social-draft behavior.

### Files modified
- `frontend/index.html`
- `frontend/css/dashboard.css`
- `DEVELOPMENT_PROGRESS.md`

### Tests passed
- 77/77 Python tests passed after the redesign.
- `node --check frontend/js/dashboard.js` passed.
- Basic HTML parsing passed.
- Runtime `/healthz` returned HTTP 200 with database `ok` and intent model `loaded`.
- Runtime `/` returned HTTP 200.

### Tests failed
- None.

### Current stopping point
- Media Studio page redesign is complete and regression-tested.
- The temporary runtime smoke-test server was stopped after verification.
- PostgreSQL remains accepting connections.

### Next incremental task
- Redesign exactly one remaining page only after this Media Studio checkpoint is committed.

## Phase 18: Shared Enterprise Page System

### Completed task
- Added a shared enterprise page system in `frontend/css/style.css` for all remaining page views.
- Standardized maximum content width, page-heading hierarchy, panel radii, table overflow, form surfaces, and mobile heading/panel behavior.
- This shared pass complements the scoped Overview, Accounting, Media Studio, and Content Studio redesigns without changing page markup or JavaScript bindings.

### Files modified
- `frontend/css/style.css`
- `DEVELOPMENT_PROGRESS.md`
- `TEST_RESULTS.md`

### Tests passed
- 77/77 Python tests passed.
- Python compilation passed for `backend/*.py` and `AI_ML_LAB/classification/*.py`.
- `node --check frontend/js/dashboard.js` passed.
- Basic HTML parsing passed.
- Browser login-page rendering passed.
- `/healthz`, `/`, and `/login` returned HTTP 200.
- PostgreSQL reported accepting connections.

### Tests failed
- None.

### Current stopping point
- Shared page-system work is complete and the live application remains listening on port 5000 under existing process PID 58368.
- No process was killed; the existing server was preserved.
- A final shared-system checkpoint is pending Git commit.

## Phase 19: Accounting, Employee Navigation, and Leave Repair

### Completed tasks
- Fixed async accounting button handlers that reused `event.currentTarget` after `await`.
- Added migration `008_accounting_transactions.sql` with a tenant-scoped transaction table and a Bank account seed.
- Added registered Accounting APIs for simple transaction classification, creation, history, and deletion.
- Added simple Money In, Money Out, and Transfer controls to the Accounting page.
- Added deterministic category suggestions for sales, rent, equipment, loans, owner capital, and operating expenses.
- Kept official P&L totals calculated from PostgreSQL journal records.
- Added Office Chat and Leave Requests links to employee navigation.
- Added employee leave-cancellation API and UI.
- Changed employee publishing defaults to direct publishing without approval; approval can be explicitly re-enabled by the tenant administrator.
- Created a PostgreSQL custom-format backup before migration `008`.

### Files modified
- `backend/app.py`
- `frontend/index.html`
- `frontend/js/dashboard.js`
- `frontend/css/dashboard.css`
- `database/migrations/007_employee_content_permissions.sql`
- `database/migrations/008_accounting_transactions.sql`
- `tests/test_accounting.py`
- `tests/test_leave_workflow.py`
- `DEVELOPMENT_PROGRESS.md`
- `TEST_RESULTS.md`
- `KNOWN_ISSUES.md`
- `DATABASE_ARCHITECTURE.md`

### Tests passed
- Full suite: 80/80 tests passed.
- Focused Accounting suite: 7/7 tests passed.
- JavaScript syntax check passed.
- Python compilation passed.
- HTML parsing passed.
- Migration `008` verified in `schema_migrations`.
- PostgreSQL readiness passed.
- Live `/healthz` returned status `ok`, database `ok`, and intent model `loaded`.
- The live Accounting transaction routes return authentication/CSRF responses rather than route-not-found responses.

### Tests failed
- Initial Accounting tests failed twice because the transaction routes were accidentally nested and not registered. The root cause was fixed and both routes are now top-level Flask routes.

### External blockers
- Live Instagram, Facebook, TikTok, and Gmail publishing/OAuth remain dependent on provider credentials and external app configuration.
- Instagram must be verified against the real connected account, redirect URI, publish scope, media accessibility, and container status.

## Phase 20: Unified Media Studio and Shared Layout Repair

### Completed tasks
- Added a single Media Studio sidebar/navigation item and removed separate Image Editor and Video Editor navigation entries.
- Added a Media Studio landing with side-by-side Image Editor and Video Editor cards.
- Added in-page return-to-landing behavior without navigating to another application.
- Replaced active dashboard styling with `frontend/css/app.css`.
- Fixed the desktop three-line sidebar button to use a true hidden state with zero-width sidebar and full-width main content.
- Fixed the HTML nesting bug that placed later dashboard pages outside `dashboard-content`.
- Added independent AI Assistant and Office Chat message/history scroll containers.
- Added image resize, aspect ratio, and watermark controls.
- Added real FFmpeg video split, transform, subtitle, audio, aspect, remove, arrange, and export controls.
- Added an AI image-generation entry that checks only a compatible local AUTOMATIC1111-style API and reports exact configuration/blocker states.

### Browser verification
- Desktop sidebar hidden width: `0px`, display `none`, main content width expanded.
- Sidebar reopened to `248px`.
- Media Studio cards rendered horizontally at desktop width.
- Image upload opened a real canvas and export saved a private media version.
- 2-second MP4 upload opened and trimmed to a real exported MP4.
- FFmpeg split produced two real MP4 clip entries.
- Subtitle/aspect/audio processing produced and saved a private transformed MP4.
- Office Chat and AI Assistant scroll containers were independently constrained.
- Page navigation reset window scroll to the top.

### Remaining external blockers
- Local AI image generation is configured as opt-in and no image model/API was configured in this environment.
- Live Meta/TikTok/Gmail/social-provider operations remain blocked by external credentials and app-review configuration.

## Phase 17: Content Studio and Shared UI Continuation

### Completed task
- Redesigned the Content Studio page with a scoped `content-studio-page` class.
- Improved the request/review split, form hierarchy, platform selection, empty/loading states, draft cards, and mobile stacking.
- Preserved every existing Content Studio ID and submission binding.
- Verified login route in an actual browser and captured the rendered page at desktop viewport.

### Files modified
- `frontend/index.html`
- `frontend/css/dashboard.css`
- `DEVELOPMENT_PROGRESS.md`

### Tests passed
- 77/77 Python tests passed.
- `node --check frontend/js/dashboard.js` passed.
- Basic HTML parsing passed.
- `/healthz`, `/`, and `/login` returned HTTP 200.
- Browser login page loaded successfully at `http://127.0.0.1:5000/login`.

### Tests failed
- None.

### Current stopping point
- Content Studio redesign is complete and the temporary server is running only for the active browser smoke test.

## Phase 21: Local Professional Poster Generator

### Completed tasks
- Added reusable poster generation modules under `AI_ML_LAB/poster_generator/`.
- Added validated local-Qwen JSON poster briefs without inventing missing company/contact information.
- Added Pillow composition for five layouts and four aspect ratios.
- Added built-in optimized gradient backgrounds and logo/uploaded background support.
- Integrated the poster generator into Content Studio/Image Creator.
- Added editable poster text, live preview, PNG/JPG download, and private media-library saving.
- Removed sidebar search navigation and favorite/star controls.
- Simplified Accounting to simple transactions, real P&L, and AI analysis; removed chart-of-accounts and manual journal-entry UI.
- Added PostgreSQL-backed Employee Activity status cards and employee presence rows.
- Improved Gmail selected-employee recipient display and exact inbox scope error handling.
- Added local BGM suggestion links and uploaded-audio BGM merging controls to Video Editor.
- Improved AI Assistant bubble/history, employee activity, security, company settings, and Gmail CSS surfaces.

### Dependencies
- Pillow was already installed (`Pillow 13.0.0`); no packages were installed.

### Backend routes added
- `POST /api/posters/generate`
- `POST /api/posters/render`
- `GET /api/posters/backgrounds`
- `GET /poster-assets/<name>`

### Files created
- `AI_ML_LAB/poster_generator/__init__.py`
- `AI_ML_LAB/poster_generator/generator.py`
- `AI_ML_LAB/poster_generator/renderer.py`
- `AI_ML_LAB/poster_generator/layouts.py`
- `AI_ML_LAB/poster_generator/typography.py`
- `tests/test_poster_generator.py`

### Tests passed
- Full suite: 82/82 tests passed.
- Poster tests rendered all five layouts at square, portrait, story, and landscape sizes.
- Browser verified a 1080×1080 rendered poster preview and PNG download.
- Browser verified Qwen poster copy generation.
- Browser verified Employee Activity PostgreSQL status cards.
- Browser verified Accounting chart/journal forms are absent and simple transactions remain.

### External blockers
- Gmail inbox requires the connected Google account to grant Gmail readonly scope. Existing connections need reconnect/consent.
- Local AI image generation remains separately blocked until `LOCAL_IMAGE_API_URL` points to a compatible local API.
- YouTube BGM links open external search; uploaded local/royalty-free audio can be merged by FFmpeg.
