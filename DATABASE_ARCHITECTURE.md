# Database Architecture

## Core relationships

- A `tenant` owns users, employees, accounting records, social accounts, content, office conversations, leave requests, media, and audit records.
- `users.tenant_id` separates tenant members from platform administrators.
- `employees` connects a tenant employee record to an optional login `users` record.
- `employee_content_permissions` controls create, edit, publish, approval, and assigned social-account access.
- Accounting entries use tenant-scoped journal entries and journal lines.
- `accounting_transactions` links simple transactions to balanced journal entries.
- Office conversations use tenant-scoped conversations and participant, message, reaction, attachment, and call tables.
- Leave requests belong to an employee and a tenant and use pending, approved, rejected, or cancelled status.

## Accounting integrity

- `accounting_journal_entries` stores the date and description.
- `accounting_journal_lines` stores debit and credit rows.
- Journal-entry creation validates tenant ownership and equal debit/credit totals.
- Simple transaction creation writes one balanced journal entry internally.
- Simple transactions are represented by `accounting_transactions` and linked to their journal entry with `ON DELETE RESTRICT`.
- P&L totals are calculated by the backend from PostgreSQL journal lines; UI and AI summaries never provide official totals.
- Migration `008_accounting_transactions.sql` adds the Bank account and direct-publishing defaults.

## Migration `008`

- Creates `accounting_transactions`.
- Adds a tenant-scoped index on transaction creation time.
- Ensures account `1010` (`Bank`) exists for each tenant.
- Changes `employee_content_permissions.require_approval` default to false.
- Updates existing publish-authorized employees to require no approval unless an administrator explicitly changes the permission later.

## Isolation

Tenant identifiers are enforced in application queries and database foreign keys. Do not expose cross-tenant account, journal, transaction, conversation, leave, or publishing records.
