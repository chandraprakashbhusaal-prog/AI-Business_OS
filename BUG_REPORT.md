# Bug report

| ID | Feature | Root cause | Fix made | Evidence / remaining work |
|---|---|---|---|---|
| BUG-001 | Gmail send failure text | Generic catch returned “Upload failed. Check database migration and available storage.” for a Gmail operation. | Gmail send now records `SENDING`, calls Gmail, and records `SENT` only after a provider message ID. Known failures become `FAILED`; uncertain delivery remains `SENDING`. | Unit tests cover mocked success, missing connection, invalid recipient, and duplicate prevention. Real Gmail was not called. |
| BUG-002 | Email identity | No automatic business/employee signature was appended. | CEO signature uses company name. Employee signature includes full name, directory position (or Employee fallback), and company name. | Mocked profile tests pass. |
| BUG-003 | Employee email authorization | Route rejected every employee and no Gmail feature grant UI existed. | CEO can grant/revoke email create/send in employee directory; backend checks `user_feature_permissions` on email operations. | Schema update not applied because PostgreSQL was unavailable. |
| BUG-004 | Mail history | Provider-confirmed sends/replies were not recorded in a dedicated workflow history with statuses. | Added additive `gmail_email_history` schema and draft/history/send persistence. | Mocked route assertions pass; PostgreSQL migration and persisted query remain unverified. |
| BUG-005 | Public entry point | `/` served dashboard, and login redirected to `/`. | Added public landing page at `/`; authenticated dashboard now uses `/app`; login returns to `/app`. | Flask route/browser test with a real DB-backed session remains pending. |
| BUG-006 | Assistant email/content actions | Assistant response text was not tied to a saved email draft or review record. | Email intent saves a DRAFT with a review CTA; content intent inserts a pending review record. | Not yet end-to-end tested with Qwen and PostgreSQL. |
| BUG-007 | Calendar premature listing | Scheduled row could be visible before content review. | Content-generation schedule rows remain pending approval and listing filters out non-scheduled statuses. | Provider publishing remains absent; tested only by source review so far. |
| BUG-008 | Generic server errors | API 500 lacked request correlation and stable error code. | API 500 now returns a structured error and request ID; production logs omit exception detail. | Unit response contract test included in `TEST_RESULTS.md`. |

No runtime 500 traceback or real Gmail provider error log was available in this environment. The PostgreSQL probe returned `OperationalError`; this is recorded as an environment blocker, not attributed to an unverified code defect.
