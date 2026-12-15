# Database audit

## Inspection performed

- Reviewed all `CREATE TABLE`, index, and constraint statements in `backend/database.py`.
- Created and verified a custom-format `pg_dump` backup before any live schema migration. The backup is stored outside the project with owner-only permissions; its contents were not displayed.
- Pre-migration read-only PostgreSQL inspection found 28 public base tables, 48 foreign-key column relationships, and existing indexes/constraints. No business row contents were read.
- A source/model backup exists at `/tmp/aibsm-phase1-backup`; it is not a live PostgreSQL backup. `ai_business_os_before_multitenancy.dump` is historical and is not represented as current.

## Code-level domains

The initializer defines tenant/user/authentication tables, permission features, employee/task/campaign tables, conversations/messages, content/media/calendar tables, provider/social account tables, Gmail message records, accounting accounts/journal entries/journal lines, audit/security events, and notifications/subscriptions.

## Additive change in this repair

- Seeded a `gmail` feature definition with `ON CONFLICT DO NOTHING`.
- Added `gmail_email_history` with tenant/user foreign keys, send lifecycle status constraint (`DRAFT`, `QUEUED`, `SENDING`, `SENT`, `FAILED`), provider ID, failure code, sent time, idempotency key slot, and tenant/time index.
- Existing `gmail_message_records` remains the mailbox-sync record. Email-send history and fetched Gmail messages serve different purposes.
- Added tenant-scoped `accounting_accounts`, `accounting_journal_entries`, and `accounting_journal_lines`, with type/amount constraints, composite tenant-aware foreign keys, and tenant/date/account indexes. Journal balancing is validated transactionally by the API.

## Migration status and safety

The Gmail-history and accounting schema use versioned, additive migrations. After the verified custom-format backup was created, migrations `001` and `002` were applied to the live PostgreSQL database. A subsequent read-only check confirmed both versions, all four migrated feature tables, and 11 indexes. The initializer was rerun to verify idempotence. The original initializer still contains the legacy baseline and an Instagram-status reconciliation update; a read-only check found zero rows affected by that update.

## Known data gaps

Not all product features requested in the master prompt have schemas or complete workflows. In particular, CRM, finance, inventory, attendance, support tickets, document management, and full task comments/projects are not complete database-backed products.
