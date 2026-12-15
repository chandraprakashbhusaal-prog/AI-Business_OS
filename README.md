# AI Business OS

Project audit, feature limits, architecture, security notes, and the roadmap:
[PROJECT_AUDIT.md](PROJECT_AUDIT.md), [FEATURE_STATUS.md](FEATURE_STATUS.md),
[ARCHITECTURE.md](ARCHITECTURE.md), [SECURITY.md](SECURITY.md), and
[IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md). Database and AI/ML details:
[DATABASE_SCHEMA.md](DATABASE_SCHEMA.md), [AI_ML_DOCUMENTATION.md](AI_ML_DOCUMENTATION.md),
and [MODEL_TRAINING_GUIDE.md](MODEL_TRAINING_GUIDE.md). Operating instructions:
[INSTALLATION_GUIDE.md](INSTALLATION_GUIDE.md), [API_DOCUMENTATION.md](API_DOCUMENTATION.md),
and [TESTING_GUIDE.md](TESTING_GUIDE.md).

AI Business OS is a Flask and PostgreSQL business workspace with authentication,
tenant isolation, an intent-classification model, local Qwen generation, content
drafting, scheduling, approval flows, and persistent AI chat history.

## Start

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example backend/.env
```

Edit `backend/.env` with your PostgreSQL and SMTP settings, then initialize the database:

```bash
.venv/bin/python backend/database.py
```

If your terminal is already inside `backend/`, run `python database.py` instead.
This initializer applies additive schema changes, including the login-throttling
and private media tables, before the application starts.

Start the local Qwen OpenAI-compatible server on port `9931`, then run:

```bash
.venv/bin/python backend/app.py
```

Open `http://127.0.0.1:5000`.

## Local AI

The NumPy/Tf-IDF intent model is loaded from `AI_ML_LAB/models`. Qwen generation
uses `LOCAL_LLM_URL` and `LOCAL_LLM_MODEL` from `backend/.env`. The application
returns a clear service-unavailable response if Qwen cannot be reached.

Content Studio uses a dedicated content-writing prompt and output cleanup path.
It accepts up to eight private image/video attachments per generation (50 MB each)
and stores their tenant-scoped references with each draft. The text-only Qwen
configuration cannot inspect media; add a visual description in Content Studio
for the caption to reflect the image/video. On a hosted deployment, set `UPLOAD_DIR`
to persistent mounted storage so uploads survive container restarts. Social networks
still require their own OAuth integrations before a draft can be published externally.

The image editor can remove backgrounds locally with rembg/U2-Net. Install the root
requirements, then start the loopback-only worker in a separate terminal:

```bash
.venv/bin/rembg s --host 127.0.0.1 --port 7000 --no-ui --threads 1 --max-sessions 1
```

The first request downloads the U2-Net model; keep `REMBG_API_URL` set to
`http://127.0.0.1:7000/api/remove` (the Flask default). Do not expose this service
to the public internet. The editor stores the transparent result as a new private
asset and leaves the original unchanged. Text color/position and transparent-area
background fill are included in saved image projects. Image and video tools have
separate tabs; video supports local FFmpeg trimming. Image/video generation and
direct social publishing are not configured. Finished media can be attached to
platform-specific drafts and submitted through the existing approval workflow.

## Provider account connections

The Connected Apps and Social Accounts pages use server-side OAuth for Gmail,
Facebook Pages, Instagram professional accounts, LinkedIn, and TikTok. Facebook
uses Facebook Login; Instagram uses the separate Instagram Login product.
Provider account IDs and encrypted tokens are stored in PostgreSQL with
the tenant and connecting user. Create a Fernet key with the command shown beside
that setting in `.env.example`, then add it and provider credentials to
`backend/.env`:

```env
INTEGRATION_TOKEN_ENCRYPTION_KEY=your_generated_fernet_key
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
GOOGLE_REDIRECT_URI=http://127.0.0.1:5000/api/integrations/google/callback
META_APP_ID=
META_APP_SECRET=
META_REDIRECT_URI=https://your-public-domain.example/api/integrations/meta/callback
META_GRAPH_VERSION=v27.0
META_OAUTH_SCOPES=pages_show_list
INSTAGRAM_APP_ID=
INSTAGRAM_APP_SECRET=
INSTAGRAM_REDIRECT_URI=https://your-public-domain.example/api/integrations/instagram/callback
INSTAGRAM_GRAPH_VERSION=v27.0
INSTAGRAM_OAUTH_SCOPES=instagram_business_basic
LINKEDIN_CLIENT_ID=
LINKEDIN_CLIENT_SECRET=
LINKEDIN_REDIRECT_URI=https://your-public-domain.example/api/integrations/linkedin/callback
LINKEDIN_OAUTH_SCOPES=openid profile email w_member_social
TIKTOK_CLIENT_KEY=
TIKTOK_CLIENT_SECRET=
TIKTOK_REDIRECT_URI=https://your-public-domain.example/api/integrations/tiktok/callback
TIKTOK_OAUTH_SCOPES=user.info.basic,video.publish
```

In Google Cloud, enable Gmail API, create a Web application OAuth client, and
register the exact Google redirect URI above. Gmail requests send, read-only,
and modify scopes for inbox and reply actions; Google may require consent-screen
setup and app verification before general release. Existing connections must be
disconnected and connected again to grant the new scopes. In Meta for Developers, add Facebook Login and register the
exact Meta redirect URI in Valid OAuth Redirect URIs. Facebook requests only
`pages_show_list` to enumerate Pages; Page publishing and engagement permissions
are not requested until those API workflows are implemented. Meta may require App
Review/Advanced Access for accounts outside the app's test roles. In the Instagram product, configure API setup with
Instagram Login and its separate redirect URI. Instagram requests
`instagram_business_basic` and exchanges the code for a long-lived token before
storing the Instagram professional account ID and username. Add
`instagram_business_content_publish` only after enabling and approving publishing.
For Meta, Instagram, LinkedIn, and TikTok, use the exact same publicly reachable HTTPS callback
URL in the provider dashboard and `backend/.env`. A `127.0.0.1` callback cannot
serve as a public HTTPS endpoint, and Flask's development server does not provide
HTTPS. For local development, expose the running app through an HTTPS tunnel and
register that tunnel URL. Sign in and start OAuth from that same HTTPS hostname;
session cookies are host-scoped, so a localhost session cannot be reused by an
ngrok callback. The callback returns to `/app#integrations`, and a mismatched
starting hostname is reported without redirecting the user away from their
current session. See the [Facebook Login HTTPS redirect requirement](https://developers.facebook.com/docs/facebook-login/changelog/).
LinkedIn publishing access may require the relevant product approval. TikTok
publishing requires its app product and approved scopes. Instagram Login does not
require a Facebook Page to be linked to the Instagram professional account.
Back up the encryption key in your secret manager: losing it makes stored provider
tokens unreadable, so affected accounts must be connected again.

Install dependencies and apply the schema migration before restarting Flask:

```bash
.venv/bin/pip install -r requirements.txt
.venv/bin/python backend/database.py
.venv/bin/python backend/app.py
```

Then sign in as the company administrator and choose a provider in Connected Apps.
The database initializer applies the provider constraint migration before the app
starts. Gmail authorization is connected and stored. The Gmail page supports AI draft
generation, manual editing, and explicit confirmation before sending. Sending
requires the Google Gmail API to be enabled, a valid refresh token, and the
approved Gmail scopes. Recent messages and website-sent mail are saved in the
tenant database. The app does not alter messages except by sending replies.
The conversational assistant remains conversational, while content and job
requests return the draft itself without a chatbot introduction. Drafts are
saved for review and are never published automatically.

To retrain and evaluate the lightweight intent classifier using the checked-in
balanced dataset, run:

```bash
.venv/bin/python AI_ML_LAB/train_intent_model.py
```

This performs a deduplicated, stratified 80/20 holdout evaluation and writes
the metrics to `AI_ML_LAB/models/evaluation_v2.json`. The current dataset is
template-heavy, so its holdout score is a development benchmark and should not
be interpreted as real-world intent accuracy until it is evaluated on varied,
independently collected requests.

## Accounting foundation

The tenant administrator dashboard includes a PostgreSQL-backed chart of
accounts, double-entry journal entries, and a date-filtered profit-and-loss
report with CSV and PDF downloads. Before using it, run the database initializer
to create the additive accounting tables:

```bash
.venv/bin/python backend/database.py
```

Journal entries are required to balance and are not editable through the app.
This is a bookkeeping foundation, not a complete accounting or tax product: it
does not yet provide invoicing, payment processing, bank reconciliation,
inventory valuation, payroll, tax calculations, or financial-standard
compliance. Choose one consistent business currency when recording amounts;
multi-currency accounting is not implemented.

## Social integrations

OAuth account connections are implemented, but they do not publish posts. Drafts,
approvals, scheduled entries, and their tenant/creator IDs are saved in PostgreSQL;
the publishing queue does not yet call provider publishing APIs or save provider
post IDs. Social analytics such as reach and engagement also require separate API
workflows and permissions.

## Production hosting

The application supports a production WSGI server and Docker. Configure these
environment variables in the hosting provider's secret manager; do not commit
`.env` files:

- `FLASK_SECRET_KEY`: a long, random secret.
- `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, and `DB_SSLMODE`.
- `APP_ENV=production`, `APP_DEBUG=false`, and `COOKIE_SECURE=true` behind HTTPS.
- `PORT`: supplied by most hosting providers.
- `PROXY_FIX_X_FOR`: set to the known number of trusted reverse proxies only
  when the provider overwrites forwarded headers; otherwise leave it at `0`.
- `LOCAL_LLM_URL` and `LOCAL_LLM_MODEL` if the Qwen endpoint is reachable from
  the hosting environment. A laptop-only `127.0.0.1` endpoint is not reachable
  from a remote host; leave it unconfigured until you provide a private model
  endpoint. AI routes then return a clear unavailable response.
- SMTP variables (`MAIL_SERVER`, `MAIL_PORT`, `MAIL_USERNAME`, `MAIL_PASSWORD`,
  `MAIL_USE_TLS`) when email is ready.

For a platform that supports a Procfile, deploy with the included `Procfile`.
For Docker, build with `docker build -t ai-business-os .` and run with the
environment variables above. The image applies the additive, idempotent schema
initializer before starting Gunicorn and runs as a non-root user. `/healthz`
reports application/model loading and checks database connectivity.

The provider still needs a reachable PostgreSQL database and HTTPS. OAuth app
credentials, SMTP credentials, and an accessible Qwen service must be configured
in the hosting secret manager before those integrations can be used.

## Current application capabilities and boundaries

Employee directory records, campaign planning, profile/company settings,
team tasks, content drafts, approval requests, calendar entries, and security/audit events
are PostgreSQL-backed. Employee directory records do not create passwords or
login accounts. Employee login access continues through the approved account
registration flow. Security Center currently reports application login events;
it is not an intrusion detection system or a substitute for a managed security
service. Social analytics such as reach, follower counts, and engagement require
platform APIs and are labeled unavailable until those connections exist.
