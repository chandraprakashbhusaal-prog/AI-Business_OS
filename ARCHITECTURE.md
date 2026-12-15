# Architecture

## Current runtime

```text
Browser
  ├── frontend/index.html
  ├── frontend/js/{app,auth,csrf,dashboard}.js
  └── frontend/css/{style,auth,dashboard}.css
             │ same-origin HTTP + session cookie + CSRF token
             ▼
Flask application (backend/app.py)
  ├── authentication, tenant checks, API handlers
  ├── NumPy/Tf-IDF intent inference (AI_ML_LAB/models)
  ├── local generation client (backend/local_ai_engine.py → Qwen endpoint)
  ├── provider OAuth/API clients
  └── PostgreSQL adapter (backend/database.py)
             │
             ▼
PostgreSQL: shared tables, tenant_id on business records
```

## Data and trust boundaries

- User and tenant identity comes from the server session, not request JSON.
- Business records are scoped by `tenant_id`; role checks are currently repeated in route handlers.
- Provider credentials are encrypted before persistence using Fernet and `INTEGRATION_TOKEN_ENCRYPTION_KEY`.
- Uploaded media is stored on disk and referenced by tenant-scoped PostgreSQL rows.
- Qwen is a separate local HTTP service. Its availability is independent of Flask and PostgreSQL.
- External OAuth providers are separate trust boundaries. Tokens and requested scopes must remain server-side.

## Current architectural risks

- `backend/app.py` combines routing, domain rules, SQL, OAuth, and provider transport. Changes require careful route-level review until modules can be extracted incrementally.
- `database.py` performs additive idempotent DDL at startup rather than using a versioned migration runner. Future changes should retain additive compatibility and introduce explicit migration versions before larger schema evolution.
- Frontend scripts share global browser state and are loaded as ordinary scripts. Avoid introducing duplicate listeners or a build system until the existing behavior is covered.
- Production Procfile uses Gunicorn with multiple workers. Any future scheduler must not run as an uncoordinated in-process loop in every worker.

## Target direction

Extract independent service modules behind existing API contracts: authentication/authorization, integrations, AI orchestration, content scheduling, and business modules. Add explicit transaction boundaries and migration versions. Keep PostgreSQL and the local Qwen HTTP contract. A future worker should use PostgreSQL-backed leases or a single separately launched worker process, not process-local timers.
