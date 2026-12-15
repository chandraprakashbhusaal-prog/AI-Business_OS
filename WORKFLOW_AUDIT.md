# Workflow audit

## Gmail compose and send

```text
AI or manual compose → PostgreSQL DRAFT → user reviews recipient/subject/body
→ explicit confirmation → PostgreSQL SENDING → Gmail API
→ SENT + provider message ID, or FAILED / uncertain SENDING
```

- The application supplies a company signature for CEOs and a name/position/company signature for employees.
- Employees need an active linked employee login and CEO-granted Gmail compose permission.
- The connected Gmail account determines the actual From mailbox; the signature does not spoof a Google sender alias.
- Qwen receives the server-resolved sender/company/role and recipient context, returns structured draft fields, and cannot choose or override the sender identity.
- Gmail status is checked against the latest tenant connection and refreshed OAuth token; missing send permission and expired authorization are reported distinctly.
- A duplicate submission for the same email record is rejected once status is SENT or SENDING.
- A network timeout after sending is ambiguous; the system keeps SENDING and asks the user to check Gmail Sent before retrying.
- Real email delivery was intentionally not exercised. Live sending still requires valid Google OAuth credentials, Gmail API access, and the user-approved send scope.

## AI Assistant email

Known email/send phrases receive a narrow deterministic route override because the existing classifier returns UNKNOWN for some common wording. Previously, the email prompt had no authenticated sender/recipient/role context and returned unstructured text that the API parsed heuristically, causing incorrect perspective and signatures. Structured Qwen drafts are now saved with server-resolved sender identity/email, and the assistant provides a review action to open the saved draft in Gmail. It never sends mail directly from chat.

## AI Assistant content

Generated content is inserted as `pending_approval` and displayed as a saved review result. It is not published or scheduled by the assistant. Generation and persistence require both Qwen and PostgreSQL.

## Content Studio and calendar

Content Studio creates persisted draft records. User submission enters review. Schedule records created with generation remain pending approval and are excluded from the calendar list until approval changes them to scheduled. The app does not currently call provider publishing APIs or run a publishing worker; a scheduled date is not proof of publication.

## Landing, authentication, and dashboard

Unauthenticated `/` renders the landing page. `/login` and `/signup` are the entry links. Successful login moves to `/app`; `/app` requires a valid server session. Direct `/index.html` visits redirect to `/app` or the public landing page.

## Remaining verification

Exercise each flow with a disposable PostgreSQL copy, test accounts for CEO/employee, and an authorized Google test account. Do not use a real customer email as an integration test without a specifically approved destination and message.
