# API overview

The Flask application serves same-origin JSON APIs under `/api/`. Authenticated writes require the session cookie and `X-CSRF-Token` double-submit value supplied by `frontend/js/csrf.js`. The server derives user and tenant identity from the authenticated session.

## Current route groups

- `/api/auth/*`: registration, OTP, login/logout, password recovery, session identity.
- `/api/admin/*`, `/api/employees`, `/api/campaigns`, `/api/tasks`: platform/company operations.
- `/api/ai/*`, `/api/conversations*`: intent, content generation, assistant, persisted chat.
- `/api/content/drafts*`, `/api/calendar/posts*`, `/api/media/*`: drafts, approval, schedule records, private media, and tenant-scoped editor projects.
- `/api/integrations*`: OAuth connection lifecycle and provider status.
- `/api/gmail/status`, `/api/gmail/employee-recipients`, `/api/gmail/messages`, `/api/gmail/draft`, `/api/gmail/drafts*`, `/api/gmail/send`, `/api/gmail/reply`: Gmail authorization and viewer/compose workflow.
- `/api/dashboard/summary`, `/api/analytics/summary`, `/api/security/events`, `/api/notifications`: tenant summaries and activity.

`GET /healthz` reports database state and Qwen network transport state. Never expose provider credentials in response bodies. A scheduled social post row currently represents a schedule record only; provider publishing APIs/workers are not present.

Before extending a route, document input bounds, response shape, authentication, role/feature permission, tenant isolation, provider failure handling, and persistence semantics. Add API contract tests for each new route.

## Gmail identity and draft contract

- `GET /api/gmail/status` is authenticated and checks the latest tenant-authorized Google connection by refreshing its OAuth access token. It returns `connected`, `not_connected`, `authorization_expired`, `missing_permission`, or `unavailable`; it never returns credentials. Connection selection matches the account used by Gmail actions.
- `GET /api/gmail/employee-recipients` is tenant-admin-only and returns active employees with valid email addresses from the authenticated tenant. Client-supplied employee IDs are revalidated against that tenant before saving or sending.
- `POST /api/gmail/draft` accepts `prompt`, a single `to` address and optional `recipient_name`, or `employee_ids` for a group email. The employee IDs must be active members of the authenticated tenant; the two recipient modes cannot be combined. Sender name, sender email, job title, and company name are resolved server-side; frontend sender/company values are ignored.
- The draft response includes `subject`, `recipient_email`, `recipient_name`, `body`, `sender_name`, `sender_email`, `company_name`, `email_type`, and `status`. The server appends the authenticated sender's signature and stores the identity/email with the PostgreSQL draft.
- `POST /api/gmail/drafts` saves edits to the same draft record, including selected employee IDs. `GET /api/gmail/drafts/<id>` reloads them. `POST /api/gmail/send` sends a group draft as one message with a BCC header, an undisclosed-recipient To header, and no employee addresses exposed to one another. The server resolves current addresses again immediately before sending. Gmail chooses the actual From mailbox. The route retains SENT/SENDING duplicate protection and stores provider message ID, send timestamp, and the recipient snapshot.
- Sending remains a separate explicit UI confirmation. Tests mock provider delivery; do not use real email addresses for test sends.

## Media editor

- `POST /api/media/upload` stores source and exported media in private tenant storage. Supported source files are validated by extension, MIME type, and file signature.
- `GET/POST /api/media/editor-projects` and `GET/PATCH /api/media/editor-projects/<id>` list, save, reopen, and update projects. Source/output assets must belong to the authenticated tenant; editor state is a bounded JSON object. The `media_editor_projects` table is introduced by migration `004`.
- `POST /api/media/<asset_id>/trim` requires an active workspace member, a tenant-owned video, and server-side FFmpeg plus ffprobe. It accepts start/end seconds, trims at most 10 minutes, stores a separate MP4 asset, and never overwrites the source.
- `POST /api/media/<asset_id>/remove-background` requires an active tenant member and an image owned by that tenant. It sends the private image to the loopback `REMBG_API_URL` service using the local `u2net` model, validates a transparent PNG response, and saves a separate asset without replacing the source. Keep the rembg server bound to `127.0.0.1`; its default port is 7000.
- `POST /api/content/drafts` remains backward-compatible with a single `platform` draft and also accepts `platforms` (Facebook, Instagram, LinkedIn, TikTok) plus tenant-owned `media_ids` to create multiple media-attached drafts. Drafts stay in the approval workflow; this endpoint never publishes.
- The image editor supports crop/rotation/flip, brightness/contrast/saturation, movable/colorized text, local background removal, transparent-background color fill, undo/redo, export, and saved projects. The video editor supports FFmpeg trimming. Image/video tabs share a project workspace; platform drafts are explicitly submitted for approval. Direct publishing, AI image generation, AI video generation, advanced timeline editing, and music catalogs are not configured.
