# Known Issues — AI Business OS (AIBSM)

Tracks active bugs, limitations, and environment constraints discovered during audit and development.

## Active / Open Issues (Being Addressed in Subsequent Phases)
1. **Virtual environment split:** `backend/.venv` lacks `flask_socketio` and `reportlab`; root `.venv` has the full dependency tree.
2. **Employee linking bug:** `POST /api/employees` tries to `INSERT INTO users` even when an existing active `users` record for that employee already exists (`test_employee_management.py` fails).
3. **LinkedIn removal pending (Phase 3):** LinkedIn routes, UI cards, `.env` entries, DB constraints, and dataset rows still exist.
4. **Instagram API unreliability (Phase 4):** Missing `instagram_business_content_publish` scope, missing container status polling, no Reels/video publishing, no token expiry/refresh check, and calendar publishing lacks Instagram support.
5. **Employee publishing & permissions (Phase 5):** Employees lack content/publishing/approval/social-account permissions; approval workflow is bypassed.
6. **External services availability:** `rembg` local background-removal API (`127.0.0.1:7000`) is not currently running on this host (returns 503 gracefully when unavailable); `llama` local Qwen server IS running on `127.0.0.1:9931`.
7. **Live OAuth/Publish limits:** External OAuth callbacks and live publishing to Meta/Instagram/TikTok/Google require valid configured provider credentials and a public HTTPS `PUBLIC_BASE_URL` tunnel at test time.
