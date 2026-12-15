# Database schema notes

PostgreSQL is the primary store. `backend/database.py` retains the historical additive bootstrap for the existing schema. New schema changes are applied from `database/migrations/*.sql` through a version-tracked `schema_migrations` table; the legacy bootstrap itself has not yet been converted to versioned migrations.

## Main domains

- Identity/tenancy: `tenants`, `users`, `pending_users`, `approval_requests`, `tenant_subscriptions`, `tenant_features`, `user_feature_permissions`.
- Security/audit: `login_attempts`, `otp_attempts`, `password_reset_otps`, `security_events`, `audit_logs`.
- Work: `employees`, `campaigns`, `employee_tasks`, `notifications`.
- AI/content: `conversations`, `messages`, `content_drafts`, `media_assets`, `content_draft_media`, `scheduled_posts`.
- Accounting: `accounting_accounts`, `accounting_journal_entries`, `accounting_journal_lines`. Entries are immutable through the current application API and must balance before insertion; P&L totals include posted revenue and expense lines by entry date.
- Integrations: `provider_connections`, `social_accounts`, `gmail_message_records`.

Most tenant business rows include a `tenant_id` foreign key. Every new business table must do the same, add indexes for common tenant queries, constrain status values, and enforce tenant ownership in SQL/API code. A nullable or client-supplied tenant ID is not authorization.

## Preserve data

Use additive DDL or a reviewed migration. Before migration, take a PostgreSQL backup with `pg_dump` and verify it can be listed/restored in a separate database. The checked-in `ai_business_os_before_multitenancy.dump` is historical and must not be treated as the current database backup.

## Gmail records

`gmail_message_records` stores message IDs, thread IDs, sender/recipient, subject, body, direction, and date under tenant scope. Limit mailbox sync to messages needed by the UI, avoid duplicate rows through the provider-message unique key, and add a tenant-approved retention/deletion policy before production use.
