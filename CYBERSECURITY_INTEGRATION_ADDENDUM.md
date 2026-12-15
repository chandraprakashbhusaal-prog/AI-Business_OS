# Cybersecurity Integration Addendum for AI Business OS

Add this section to the development prompt after **Section 10: Complete Dashboard and Business Modules**. Treat cybersecurity as a first-class product capability throughout the backend, UI, database, and AI workflows, rather than only as a generic Security Center page.

## Cybersecurity Operations Module

Build a defensive cybersecurity workspace for the business's own systems and accounts. Keep every feature authorized, tenant-scoped, auditable, and focused on prevention, detection, response, and recovery. Do not add offensive features such as exploit execution, credential theft, stealth, persistence, or unauthorized scanning.

### Security Center capabilities

- Provide a security overview with risk status, recent alerts, unresolved incidents, and recommended actions. Derive all counts and statuses from persisted records.
- Record security events for successful and failed logins, OTP failures, password resets, session revocation, role and permission changes, employee lifecycle changes, suspicious activity, and security configuration changes.
- Detect practical account risks, including repeated failed logins, unusual login patterns where reliable signals exist, stale sessions, disabled accounts attempting access, and changes to privileged roles. Use configurable thresholds, deduplication, and alert severity; avoid claiming geographic or device certainty when the available data does not support it.
- Provide incident management: create, assign, acknowledge, investigate, resolve, and close incidents; capture severity, timestamps, affected accounts/resources, notes, and a tamper-evident event history. Do not expose incident details across tenants.
- Provide account protection controls: view active sessions, revoke a session, revoke all sessions, require re-authentication for sensitive actions, and guide users to enable MFA when an MFA provider is configured. Never imply MFA is enabled when it is not.
- Provide a security checklist for business owners covering password and MFA practices, access review, backups, software updates, phishing awareness, and incident contacts. Track acknowledgements and review dates without presenting checklist completion as proof of security.
- Include safe, non-invasive configuration checks for the application itself, such as debug mode, HTTPS/cookie settings, secret configuration presence (report presence only), dependency update status when available, and database backup status when integrated. Never display secret values.
- Allow authorized administrators to export a tenant-scoped security event report with sensitive fields minimized and access to the export audited.

### Data model and API requirements

- Add PostgreSQL-backed security events, incidents, incident activity, session records, and security checklist/review records as appropriate to the existing schema.
- Include tenant ownership, actor, event type, severity, outcome, relevant resource reference, safe metadata, and creation timestamp. Index common tenant, time, severity, and status queries.
- Treat audit/security events as append-only through normal application APIs. Restrict access to security data by role and tenant; never accept tenant IDs or actor identity as trusted client input.
- Use transactions for event-plus-action workflows. Avoid storing passwords, OTPs, reset/invitation tokens, access tokens, or unnecessary full IP/device data in event metadata. Define and document retention and redaction behavior.
- Add rate limits and generic responses for authentication endpoints to reduce account enumeration. Protect session cookies, rotate session identifiers after authentication/privilege changes, and support server-side revocation.
- Validate uploaded files by content and size, store them outside executable paths, and use generated filenames. Keep CSRF, output encoding, parameterized SQL, secure headers, and safe error handling active across the application.

### Cybersecurity-aware AI

- Add defensive intents such as `security_overview`, `review_login_activity`, `explain_security_alert`, `security_checklist`, and `incident_help` to the intent dataset and evaluation.
- AI may summarize records the signed-in user is authorized to see and explain general defensive guidance. It must not make authorization decisions, investigate systems beyond supplied data, change security settings, revoke sessions, or close incidents without an explicit user action and server-side permission check.
- Treat chat text, uploaded content, and event metadata as untrusted input. Prevent prompt injection from turning the assistant into a tool for exposing secrets or crossing tenant boundaries. Do not send secrets or unnecessary personal data to Qwen.
- Clearly distinguish recorded facts, likely interpretations, and recommendations. If evidence is missing, say so; never invent an attack, compromise, location, or remediation result.

### Required security verification

Verify tenant isolation for security events, incidents, and exports; role restrictions; session revocation; event append-only behavior; alert threshold/deduplication behavior; safe metadata redaction; and error handling when optional security integrations are unavailable. Include tests for attempted cross-tenant reads and unauthorized administrative actions. Report actual results and any controls that remain unconfigured.

### Security product boundary

This module is a business security monitoring and response aid, not a substitute for a managed security provider, penetration test, incident-response team, or legal/compliance review. Present that boundary in administrator documentation without overstating the application's detection coverage.
