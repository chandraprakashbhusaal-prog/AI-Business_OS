# API audit

The Flask API uses same-origin sessions and a CSRF double-submit token for unsafe requests. Route-level authentication and tenant scoping are present but are not yet centralized, so route-specific tests remain necessary.

## Repaired/extended routes

| Route | Purpose | Auth/permission | Persistence |
|---|---|---|---|
| `GET /api/auth/me` | Return user, company, and Gmail compose permission | Active authenticated account | Reads users, tenant, and permission rows |
| `POST /api/gmail/draft` | Generate and save an AI email draft | Active user with CEO role or Gmail compose grant | `gmail_email_history` DRAFT |
| `GET,POST /api/gmail/drafts` | List or save/update owned drafts | Active user with Gmail compose grant | `gmail_email_history` |
| `GET /api/gmail/drafts/<id>` | Fetch one owned draft for review | Active user with Gmail compose grant | Tenant/user-scoped read |
| `GET /api/gmail/history` | Read tenant history for CEO or own history for employee | Active workspace | `gmail_email_history` |
| `POST /api/gmail/send` | Confirmed send through Gmail API | Active user with Gmail compose grant + connected Gmail token | Marks SENDING before provider; SENT only after provider ID; saves Gmail record/audit |
| `GET,POST /api/employees` | List employees or create a personnel record, optionally with a linked employee login | Tenant administrator | Employee and optional active user account are created transactionally; login uses email and stores only a password hash |
| `PATCH /api/employees/<id>/permissions/email` | CEO grants/revokes compose/send | Tenant admin | `user_feature_permissions` and audit log |
| `GET /healthz` | Database and Qwen transport diagnostic | Public health route | Read-only probe |
| `GET /` and `GET /app` | Public landing and authenticated dashboard shell | `/app` checks session | No record mutation |
| `GET,POST /api/accounting/accounts` | Seed/list a tenant chart or add a new account | Active tenant administrator | `accounting_accounts` |
| `POST /api/accounting/journal-entries` | Validate and record balanced journal lines | Active tenant administrator; account ownership checked | `accounting_journal_entries`, `accounting_journal_lines`, audit log |
| `GET /api/accounting/reports/profit-and-loss[.csv|.pdf]` | Date-filtered P&L JSON or downloadable export | Active tenant administrator | Aggregates tenant-owned posted journal lines |

Static URL comparison on 2026-12-15 matched 41 unique dashboard API references to route templates after query-string and path-parameter normalization. This is not a substitute for workflow or database integration tests.

## Error and response behavior

Gmail provider responses are mapped to safe error codes/messages. Tokens, raw provider bodies, and secrets are not returned. API 500 responses carry `error.code`, `error.message`, and `error.request_id` while preserving a top-level message for current frontend callers.

## Not verified

The current live database's migration versions and schema metadata were verified read-only. No employee login was created in the live database, no accounting transaction was posted, and no real OAuth refresh, Gmail send, inbox sync, or social publishing call was performed.
