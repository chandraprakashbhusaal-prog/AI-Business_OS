# Installation guide

1. Create a Python virtual environment and install root dependencies: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`.
2. Copy `.env.example` to `backend/.env`; provide a strong `FLASK_SECRET_KEY`, PostgreSQL connection settings, and a generated Fernet integration key. Do not commit `backend/.env`.
3. Start PostgreSQL and initialize the additive schema: `.venv/bin/python backend/database.py`.
4. Start the local OpenAI-compatible Qwen server on port 9931 and verify `LOCAL_LLM_URL` points to its chat completions route.
5. Start Flask: `.venv/bin/python backend/app.py`.
6. Open `http://127.0.0.1:5000`. Provider OAuth requires exact callback URLs and external app configuration. Gmail inbox/reply requires the requested scopes and reconnection after scope expansion.

Do not use the historical SQL dump as a replacement for a current database. On production, configure secrets through the host's secret store, HTTPS, `COOKIE_SECURE=true`, reachable PostgreSQL, persistent upload storage, and a production WSGI server.
