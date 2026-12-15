# Complete Project Audit & Architecture Report — AI Business OS (AIBSM)

**Audit Date:** 2026-12-15
**Project Root:** `/home/cyber_chandra/Desktop/AI-Security Business OS`
**Target Environment:** Parrot OS Linux (Intel Core Ultra 5 125H, ~15 GB RAM, Intel integrated graphics, no NVIDIA GPU)

---

## 1. Existing Architecture

- **Backend:** Monolithic Flask + Flask-SocketIO server (`backend/app.py`, 7,799 lines) using `psycopg` v3 direct SQL queries against PostgreSQL (`backend/database.py`, 1,309 lines) and additive SQL migrations (`database/migrations/001`–`005`).
- **Email & OTP:** `backend/email_service.py` sends SMTP verification and password-reset OTPs.
- **Local AI Engine:** `backend/local_ai_engine.py` (1,113 lines) calls the locally hosted Qwen OpenAI-compatible HTTP endpoint (`http://127.0.0.1:9931/v1/chat/completions`, verified listening via `llama` PID 1640) and provides rule-based fallbacks for CV keyword matching, analytics aggregation, and security event screening.
- **Frontend:** Static multi-page authentication (`landing_page.html`, `login.html`, `signup.html`, `verify-otp.html`, `forgot-password.html`, `approval-pending.html`) + SPA-style dashboard (`frontend/index.html`, 3,074 lines) powered by `frontend/js/csrf.js` + `frontend/js/dashboard.js` (4,647 lines) and `frontend/css/style.css` + `frontend/css/dashboard.css`. Legacy `frontend/js/app.js` is not loaded.
- **Database:** PostgreSQL (`ai_business_os` on `127.0.0.1:5432`) with 46 tables and 5 applied migrations (`001`–`005`). Multi-tenant isolation uses `tenant_id` foreign keys on tenant-scoped tables.
- **ML Pipeline:** `AI_ML_LAB/train_intent_model.py` trains a TF-IDF + 2-layer MLPClassifier and exports weights to `AI_ML_LAB/models/intent_model_v2.npz`, `tfidf_vectorizer_v2.joblib`, and `labels_v2.json` for NumPy inference in `backend/app.py`.

## 2. Folder and File Structure

- `backend/` — `app.py`, `database.py`, `email_service.py`, `local_ai_engine.py`, `create_super_admin.py`, `.env`, `uploads/`, obsolete `.backup*` files, and an incomplete `backend/.venv/`.
- `frontend/` — `index.html`, `landing_page.html`, `login.html`, `signup.html`, `verify-otp.html`, `forgot-password.html`, `approval-pending.html`, `css/` (`style.css`, `dashboard.css`, `auth.css`, `landing.css`), `js/` (`csrf.js`, `auth.js`, `dashboard.js`, unused `app.js`), `assets/` (empty).
- `database/migrations/` — `001_gmail_email_history.sql` through `005_office_content_hr.sql`.
- `AI_ML_LAB/` — `train_intent_model.py`, `datasets/raw/` (`model.csv`, `model_v2.csv`, `analytics_batch_01.csv`), `datasets/processed/`, `models/` (`intent_model_v2.npz`, `tfidf_vectorizer_v2.joblib`, `labels_v2.json`, `evaluation_v2.json`), `generation/` (`generator.py`, `train_generator.py`, empty `data/generation_data.csv`), `notebooks/`, empty `tests/*.py`.
- `tests/` — 8 `unittest` modules (`test_accounting.py`, `test_database_migrations.py`, `test_email_workflow.py`, `test_employee_management.py`, `test_health.py`, `test_intent_classifier.py`, `test_media_editor.py`, `test_meta_oauth.py`).
- `.venv/` — Primary root Python 3.13.5 virtual environment containing Flask, Flask-SocketIO, psycopg, cryptography, scikit-learn, torch, rembg, reportlab, etc.

## 3. Technologies and Dependencies

- Python 3.13.5, Flask 3.1.3, Flask-SocketIO 5.7.2, Gunicorn 27.0.1, psycopg 3.3.9, cryptography 51.0.1 (Fernet), python-dotenv 1.2.4, reportlab 5.1.3.
- ML/Media: numpy 2.5.5, scikit-learn 1.9.1, joblib 1.6.0, pandas 3.1.2, torch 2.15.0 (CPU), pillow 13.0.0, rembg 2.0.92, FFmpeg & ffprobe (`/bin/ffmpeg`, `/bin/ffprobe`).
- Database: PostgreSQL on `127.0.0.1:5432`.
- Frontend: Vanilla HTML5, CSS3, ES2020+ JavaScript, HTML5 Canvas 2D, WebRTC, Socket.IO 4.8.1 client.

## 4. Existing Features and Status

- **Working:** Registration + OTP email verification + Super Admin approval workflow; login/logout/password reset; Accounting (Chart of Accounts, balanced journal entries, P&L, CSV/PDF export, AI analysis); Gmail OAuth + AI draft + BCC employee send + inbox/reply; Facebook Pages OAuth/token connection + text/photo/video publishing + post metrics; Leave requests; Tasks; Campaigns; Security Events feed; Audit Logs.
- **Partially Working:** Employee Management (existing-user linking bug); Office Chat (text + WebRTC signaling work, lacks attachments, read counts, role-based group controls, and employee sidebar navigation); Media Editor (separate tabs, basic Canvas/FFmpeg trim only); Content Studio (creates drafts & publishes directly, bypasses approval & lacks permissions/previews).

## 5. Broken Features

1. `backend/.venv` lacks `flask_socketio` and `reportlab` — running tests or app from `backend/.venv` fails at import time.
2. `tests/test_employee_management.py::test_existing_employee_login_must_be_linked_without_creating_a_new_one` **fails**: `create_employee()` in `backend/app.py` inserts into `users` even when `account` already exists (`if create_login_account:` instead of `if create_login_account and not account:`).
3. **Instagram API integration:** Default scope is only `instagram_business_basic` (missing `instagram_business_content_publish`), container status polling (`status_code == "FINISHED"`) is missing before `media_publish`, Reels/video publishing is unsupported, `public` media endpoint only allows `image/jpeg` (blocking MP4 video containers), token expiration/refresh is not checked, and calendar publishing (`publish_calendar_post`, `publish_due_calendar_posts`) only implements Facebook.
4. **Employee Content Publishing & Permissions:** No per-employee content/publishing/approval/social-account permissions exist; Content Studio & Media Editor bypass CEO approval; `decide_content_draft` queues `content_publishing_jobs` with `status='QUEUED'` that no background worker ever executes; `publish_due_calendar_posts` only starts under `__main__` (not WSGI) and holds DB locks during external HTTP calls.
5. **HTML Nesting Bug:** `frontend/index.html` line 1613 has an extra closing `</section>` inside `#page-studio`, breaking DOM hierarchy for subsequent views.
6. **Employee Navigation Gap:** `office-chat`, `leave`, and `media-editor` are missing from the employee sidebar navigation in `frontend/index.html`.

## 6. Incomplete Features

- Unified Inbox (`#page-inbox`) is a nonfunctional placeholder with disabled inputs and no backend endpoints.
- Jobs & Recruitment and CV Screening have no dedicated pages or CRUD workflows.
- Content Studio lacks platform previews, hashtag suggestions, content improvement, version history, and per-platform independent status breakdown in UI.
- Unified Media Studio is split into two tabs/links and lacks aspect ratio presets (1:1, 4:5, 9:16, 16:9), shapes, overlays, filters, logos/watermarks, subtitles, background audio, video split/arrange/transitions.
- Internal Company Feed / Announcements system does not exist.
- Notification Center lacks mark-as-read and unread badge API/UI.

## 7. Duplicate or Unnecessary Code

- Monolithic `backend/app.py` (7,799 lines) and `frontend/js/dashboard.js` (4,647 lines).
- Unused legacy `frontend/js/app.js` (605 lines).
- Backup files inside `backend/` (`app.py.backup*`, `local_ai_engine.py.backup`, `.env.backup-instagram`).
- Duplicate `@app.after_request` hooks (`add_browser_permissions_policy` and `add_security_headers`) with conflicting `Permissions-Policy`.
- LinkedIn integration remnants across backend, database constraints, frontend, AI engine, `.env`, and datasets (to be completely removed).

## 8. Security Vulnerabilities

1. **DOM XSS Hygiene:** `dashboard.js` uses `.innerHTML` in `accountingAiResult` and `createMessageElement` (even with HTML-entity escaping, safe DOM nodes should replace `innerHTML`).
2. **Missing Backend RBAC for Content & Publishing:** Employees can publish directly to company social accounts via `/api/content/drafts/<id>/submit` and `/api/calendar/posts/<id>/publish` without permission checks or approval enforcement.
3. **Conflicting `Permissions-Policy` Header:** Fragile registration order between two `@app.after_request` handlers.
4. **Missing Rate Limiting on Password Reset & OTP Endpoints:** `/api/auth/forgot-password` has no IP/email rate limiting.
5. **Token Expiration Handling:** `provider_connections.expires_at` is stored but not verified or refreshed before API calls; expired connections still report as connected.
6. **Public Signed Media Scope:** `/api/media/public/<uuid:asset_id>` only serves `image/jpeg` and lacks video support for Instagram Reels.

## 9. Database Problems

- `provider_connections_provider_check` constraint includes `'linkedin'`.
- `employees` / `users` lacks `'manager'` role support and granular content/publishing/social-account permission tables.
- Missing tables for `content_draft_versions`, `company_announcements` / feed, `job_postings`, `job_applications`, `inbox_items`, and `ml_model_registry`.
- Background scheduler holds `FOR UPDATE SKIP LOCKED` transaction open across external HTTP calls.

## 10. ML / AI Problems

- `AI_ML_LAB/models/evaluation_v2.json` claims `1.0` accuracy on templated `model_v2.csv`, yet `mean_confidence` is `0.214` (stopped at 28 iterations). `model_v2.csv` also contains LinkedIn examples.
- `AI_ML_LAB/generation/data/generation_data.csv` is empty (header only), so `train_generator.py` cannot train.
- `AI_ML_LAB/tests/*.py` are 0 bytes.
- 18 required AI/ML tasks lack real trained scikit-learn/CPU-efficient models (most are either missing or hardcoded rules): customer message classification, comment classification, content category classification, hashtag suggestion, CV-to-job TF-IDF/cosine + skill matching, security event classification & anomaly detection, business recommendation/analytics interpretation.
- `local_ai_engine.py` includes `linkedin` in `SUPPORTED_PLATFORMS` and defaults `generate_job_vacancy` to `linkedin`.

## 11. Frontend and UI/UX Problems

- Extra `</section>` tag in `frontend/index.html` line 1613 breaks page structure.
- Employees missing sidebar access to Office Chat, Leave Requests, and Media Studio.
- Visual design lacks a cohesive modern SaaS design system, relies on native `alert()`/`confirm()`/`prompt()`, lacks toast notifications, custom confirmation dialogs, empty/loading/error states, and has inconsistent spacing/layouts across pages.
- LinkedIn cards/checkboxes/options scattered across 6+ views.

## 12. Missing Features Required for a Professional Business Platform

- Jobs & Recruitment + CV Screening & Candidate-Job Matching.
- Unified Inbox (customer messages, comments, Gmail integration, ML classification, AI suggested replies).
- Internal Company Feed / Announcements + enhanced Office Chat (attachments, read status, role-based groups).
- Unified Media Studio (image + video in one workspace with aspect ratios, shapes, overlays, watermarks, filters, subtitles, audio, split/merge/transitions).
- Granular Role & Permission Editor (Super Admin, Company Admin, Manager, Employee) + Approval Workflow + Content Version History.
- Notification Center, Global Search / Command Palette (`Ctrl+K`), Health Monitoring, Scheduled Failure Alerts, Data Export.
