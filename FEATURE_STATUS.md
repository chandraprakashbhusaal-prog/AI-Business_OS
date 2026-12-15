# Feature status

Status reflects code inspected on 2026-12-15. “Partial” means some working paths exist but the end-to-end workflow is incomplete.

| Area | Status | Evidence / limit |
|---|---|---|
| Authentication and OTP | Partial | Flask routes and PostgreSQL records exist; SMTP and database-backed flow require configured services. |
| Tenant separation | Partial | Tenant IDs and route checks are broadly present; systematic isolation tests are missing. |
| CEO/employee roles | Partial | Roles and employee records exist; permissions are not consistently feature-granular. |
| Feature permissions | Partial | `user_feature_permissions` table exists; editor and complete enforcement are absent. |
| Intent classification | Implemented, weakly validated | Matched NumPy/TF-IDF artifacts load; templated holdout score must not be generalized. |
| Local language generation | Integration present | Requires Qwen server at configured endpoint; no external paid AI API fallback. |
| Content drafts and approvals | Partial | Generation, persistence, and approval routes exist; provider publish not implemented. |
| Content calendar | Partial | PostgreSQL schedule rows and list UI exist; no real posting worker/provider publication. |
| Gmail OAuth/send | Partial | Scope/API workflow exists; OAuth consent and provider permissions required. |
| Gmail reader/reply | Partial | Routes and database persistence exist; reconnect with approved read/modify/send scopes required. |
| Social account OAuth | Partial | Connection flows exist; publishing and social analytics are not established. |
| Campaigns and tasks | Partial | PostgreSQL-backed CRUD/assignment paths exist; needs workflow tests and richer collaboration. |
| Employee directory | Partial | Directory is not a complete HR or attendance system. |
| Dashboard/analytics | Partial | Internal operational counters exist; no verified revenue, finance, or external engagement data. |
| Basic accounting | Implemented foundation | Tenant-scoped chart of accounts, balanced journal entries, P&L report, CSV, and PDF export; no invoicing, payments, tax, reconciliation, or accounting-standard compliance. |
| Security events | Partial | Login/audit signals exist; not an intrusion detection or vulnerability scanner. |
| CRM, sales, finance, inventory | Not implemented as complete modules | No end-to-end schema/API/UI workflows verified. |
| Helpdesk, documents, knowledge base | Not implemented as complete modules | No permissioned end-to-end workflow verified. |
| Image/video editor | Not implemented | Existing upload/preview paths do not constitute an editor. |
| Automated test suite | Early | Two standard-library unit test modules cover health and classifier contracts; integration and browser tests remain to be built. |

No revenue, customer, follower, or financial metrics should be fabricated to fill dashboard gaps.
