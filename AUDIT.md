# Project Audit

## Architecture

- Flask serves the frontend and REST APIs.
- PostgreSQL is the primary database.
- Authentication uses secure Flask sessions and OTP verification.
- Intent classification uses the NumPy/Tf-IDF model under `AI_ML_LAB/models`.
- Natural-language generation uses a local OpenAI-compatible Qwen endpoint.

## Audit findings addressed

- Added PostgreSQL migrations for conversations, messages, drafts, scheduled posts,
  social-account status, and notifications.
- Added tenant/user ownership checks to chat and workspace workflows.
- Persisted AI assistant messages across page refreshes and login sessions.
- Persisted generated content drafts from Content Studio.
- Added PostgreSQL-backed calendar creation and listing.
- Added real dashboard summary values for draft, schedule, publication, approval,
  social-account, and employee counts.
- Added environment-based Qwen URL/model configuration.
- Added setup documentation and an environment template.
- Added server-side content draft approval/rejection workflows.

## External configuration still required

- SMTP credentials for real OTP email delivery.
- Local Qwen server availability for language generation.
- OAuth credentials and publishing APIs for Facebook, Instagram, LinkedIn,
  TikTok, and Gmail.

## Verification performed

- Python syntax compilation passed.
- JavaScript syntax checks passed.
- An earlier environment run reported PostgreSQL initialization/migrations passed; the database was unavailable during the latest pass.
- Flask started on port 5001 and returned HTTP 200 for the main page.
- Protected API smoke checks returned HTTP 401 without a session.
- Custom intent classifier correctly classified a social-content prompt.
- The original intent model and packaged test arrays had incompatible feature dimensions (2,108 versus 346).
- Added a reproducible stratified training/evaluation workflow and regenerated the NumPy model, vectorizer, and label map from `model_v2.csv`.
- The deduplicated 80/20 split scored 100% on 400 held-out rows. The source dataset is highly templated, so this is only a development benchmark, not a credible estimate of production accuracy.
- Content Studio and content-related assistant requests now use the dedicated content generation engine and clean common conversational introductions/sign-offs.
- Classifier checks for representative content, vacancy, security, unrelated, and out-of-vocabulary requests returned expected intents; unrelated and OOV requests are now classified as unknown.
- Python syntax compilation passed for the changed AI modules.
- The local Qwen endpoint was unavailable during the latest generation check (`127.0.0.1:9931`). Generation correctly returned a service error instead of claiming success. Start the local Qwen server to verify generated copy end to end.

## Full-project integration pass

- Removed the duplicate dashboard/auth/navigation runtime from the HTML entry point; the two scripts had conflicting role maps and CEO default-page behavior.
- Added PostgreSQL-backed employee records, edits, filters, deactivate/reactivate actions, tenant status controls, user suspension controls, campaign planning, team tasks, profile/company settings, content approval review, and stored analytics summaries.
- Added server-side role and tenant checks for these routes, CSRF token validation for unsafe API requests, login throttling, session-version invalidation, security headers, and audit/security records for the added operations.
- Added Gunicorn and Docker deployment configuration, production secret checks, a database health endpoint, and SMTP settings that match the environment template.
- Repaired the empty forward-propagation notebook, replaced the empty loss notebook with a runnable example, and documented older processed arrays and the separate LSTM generator as experiments rather than production components.
- Static verification passed for Python compilation, JavaScript parsing, notebook JSON parsing, HTML script references, representative classifier labels, and CSRF/authentication gates.
- The initial audit could not reach PostgreSQL or the local Qwen endpoint. In the later verified phase, PostgreSQL migrations were applied after backup and the local Qwen transport was reachable; live Qwen inference and new employee/accounting writes remain untested.

## Product boundaries still requiring integrations

- Social OAuth publishing and social inbox/reply APIs are not live connections; the UI reports that credentials and integration work are required.
- Follower, reach, and engagement analytics require external platform data. Current analytics show internal drafts, scheduled posts, approvals, and publication records.
- Employee records can be created with or without a linked login. Tenant administrators can create an active employee login with an initial password; only its hash is stored, and the employee email is the login ID.
- Email sending depends on SMTP configuration. The database-backed security feed currently records application login activity and is not an intrusion detection service.
- Database migrations are additive and idempotent, but PostgreSQL must be reachable before the service can start in a hosted environment.
