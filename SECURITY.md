# Security notes

## Existing controls observed

- Password hashing uses Werkzeug helpers; authentication is session based.
- Unsafe `/api/` methods are checked for a server-issued CSRF token.
- Session cookies are HttpOnly and SameSite Lax; Secure depends on `COOKIE_SECURE` and production configuration.
- Basic response headers, upload size limits, login throttling, tenant IDs, role checks, and audit/security tables exist.
- Integration tokens are encrypted at rest using a configured Fernet key.
- OAuth callback access-log query strings are redacted.

## Important limits

- This source review is not a penetration test, dependency audit, or guarantee of security.
- The current security page is based on application events, not endpoint telemetry or intrusion detection.
- Authorization is implemented across many route functions; it needs automated tests and a centralized permission service.
- Uploaded file validation/storage and tenant access require focused adversarial testing.
- `.env` and provider secrets must not be committed, copied into docs, returned to browser responses, or included in backups. `.env.example` must contain placeholders only.
- A populated Google OAuth client secret was found in `.env.example` during the 2026-12-15 review and removed. Rotate the corresponding provider credential because removing a value from a local file does not invalidate copies or history elsewhere.
- Fernet key loss makes provider credentials unreadable. Back it up in a secret manager, separately from the database.
- Gmail body persistence is sensitive tenant data; production needs an explicit retention/deletion policy and least-privilege access.
- Avoid logging prompt contents, mail bodies, OAuth tokens, passwords, OTPs, and reset tokens.

## Safe operating rules

- Do not perform destructive database changes without an independently verified database backup and migration plan.
- Restrict OAuth scopes to needed actions and reauthorize when scopes change.
- Require explicit user confirmation for sending mail, publishing content, and other external actions.
- Treat user-provided AI content as untrusted input; escape it in HTML and never execute model output.
- Keep security results evidence-based and label unavailable checks as unavailable.
