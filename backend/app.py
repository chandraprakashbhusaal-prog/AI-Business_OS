
import os
import re
import sys
import logging
import hmac
import hashlib
import secrets
import json
import csv
import io
import math
import shutil
import subprocess
import tempfile
import urllib.request
import urllib.error
import urllib.parse
import uuid
import base64
import socket
import struct
import threading
from datetime import date
from decimal import Decimal, InvalidOperation
from email.message import EmailMessage
from email import policy
from email.parser import BytesParser

import numpy as np
import joblib

from pathlib import Path
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from flask import (
    Flask,
    request,
    jsonify,
    Response,
    send_from_directory,
    session,
    redirect,
    g
)
from werkzeug.utils import secure_filename
from werkzeug.middleware.proxy_fix import ProxyFix
from flask_socketio import SocketIO, emit, join_room, leave_room

from dotenv import load_dotenv

from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)
from psycopg.errors import UniqueViolation

from database import get_connection
from email_service import generate_otp, send_otp
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet


# ==================================================
# CONFIGURATION
# ==================================================

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
FRONTEND_DIR = PROJECT_DIR / "frontend"
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", str(BASE_DIR / "uploads"))).resolve()
sys.path.insert(0, str(PROJECT_DIR / "AI_ML_LAB"))
ALLOWED_MEDIA_TYPES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".webp": "image/webp", ".gif": "image/gif", ".heic": "image/heic",
    ".heif": "image/heif", ".mp4": "video/mp4",
    ".mov": "video/quicktime", ".webm": "video/webm",
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4",
    ".wav": "audio/wav", ".aac": "audio/aac",
}

load_dotenv(BASE_DIR / ".env")
REMBG_API_URL = os.getenv("REMBG_API_URL", "http://127.0.0.1:7000/api/remove")

APP_ENV = os.getenv("APP_ENV", "development").lower()
APP_DEBUG = os.getenv("APP_DEBUG", "false").lower() == "true"
APP_PORT = int(os.getenv("PORT", "5000"))
APP_HOST = os.getenv("APP_HOST", "0.0.0.0" if APP_ENV == "production" else "127.0.0.1")

# Import after loading backend/.env so the local engine uses configured Qwen settings.
from local_ai_engine import (
    generate_ai_content,
    generate_email_draft,
    generate_comment_reply,
)
from poster_generator import generate_poster_content, PosterRenderer
from social_publishing import (
    IntegrationError,
    ensure_instagram_connection_valid,
    normalize_scopes,
    publish_to_facebook,
    publish_to_instagram,
    refresh_instagram_long_lived_token,
)

app = Flask(
    __name__,
    static_folder=str(FRONTEND_DIR),
    static_url_path=""
)
socketio = SocketIO(app, cors_allowed_origins=[], async_mode="threading")


@app.after_request
def add_browser_permissions_policy(response):
    response.headers["Permissions-Policy"] = "camera=(self), microphone=(self), geolocation=()"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@socketio.on("connect")
def office_socket_connect(_auth=None):
    user = get_authenticated_user()
    if not user or user[4] != "active" or not user[5]:
        return False
    join_room(f"tenant:{user[5]}")
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT conversation_id
                FROM office_conversation_participants
                WHERE tenant_id=%s AND user_id=%s AND left_at IS NULL
            """, (user[5], user[0]))
            for row in cursor.fetchall():
                join_room(f"office:{row[0]}")
    socketio.emit("office_presence", {
        "user_id": user[0], "online": True,
    }, room=f"tenant:{user[5]}")
    return True


@socketio.on("office_typing")
def office_socket_typing(data):
    user = get_authenticated_user()
    if not user:
        return
    conversation_id = data.get("conversation_id")
    try:
        conversation_id = int(conversation_id)
    except (TypeError, ValueError):
        return
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT 1 FROM office_conversation_participants
                WHERE conversation_id=%s AND tenant_id=%s AND user_id=%s AND left_at IS NULL
            """, (conversation_id, user[5], user[0]))
            if not cursor.fetchone():
                return
    emit("office_typing", {
        "conversation_id": conversation_id,
        "user_id": user[0],
        "name": user[1],
        "typing": bool(data.get("typing")),
    }, room=f"office:{conversation_id}", include_self=False)


@socketio.on("office_call_signal")
def office_socket_call_signal(data):
    user = get_authenticated_user()
    if not user:
        return
    conversation_id = data.get("conversation_id")
    target_user_id = data.get("target_user_id")
    try:
        conversation_id = int(conversation_id)
        target_user_id = int(target_user_id) if target_user_id is not None else None
    except (TypeError, ValueError):
        return
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT 1 FROM office_conversation_participants
                WHERE conversation_id=%s AND tenant_id=%s AND user_id=%s AND left_at IS NULL
            """, (conversation_id, user[5], user[0]))
            if not cursor.fetchone():
                return
    emit("office_call_signal", {
        "conversation_id": conversation_id,
        "sender_id": user[0],
        "target_user_id": target_user_id,
        "type": str(data.get("type") or "")[:20],
        "payload": data.get("payload"),
    }, room=f"office:{conversation_id}", include_self=False)


class OAuthCallbackLogRedaction(logging.Filter):
    """Prevent one-time OAuth codes and state values from entering access logs."""
    def filter(self, record):
        message = record.getMessage()
        sanitized = re.sub(
            r"(/api/integrations/(?:google|meta|instagram|tiktok)/callback)\?[^\s\"']+",
            r"\1?[redacted]",
            message,
        )
        if sanitized != message:
            record.msg = sanitized
            record.args = ()
        return True


for access_logger_name in ("werkzeug", "gunicorn.access"):
    logging.getLogger(access_logger_name).addFilter(OAuthCallbackLogRedaction())

app.config["MAX_CONTENT_LENGTH"] = 55 * 1024 * 1024
TRUSTED_PROXY_HOPS = max(0, int(os.getenv("PROXY_FIX_X_FOR", "0")))
if TRUSTED_PROXY_HOPS:
    # Configure only when the hosting proxy overwrites forwarded headers.
    app.wsgi_app = ProxyFix(
        app.wsgi_app,
        x_for=TRUSTED_PROXY_HOPS,
        x_proto=TRUSTED_PROXY_HOPS,
        x_host=0,
        x_port=0,
    )

app.secret_key = os.getenv("FLASK_SECRET_KEY")

if not app.secret_key:
    raise RuntimeError("FLASK_SECRET_KEY is missing from backend/.env")
if APP_ENV == "production":
    if len(app.secret_key) < 32 or "replace" in app.secret_key.lower() or "change-me" in app.secret_key.lower():
        raise RuntimeError("Production requires a unique FLASK_SECRET_KEY of at least 32 characters.")
    if APP_DEBUG:
        raise RuntimeError("APP_DEBUG must be false in production.")
    if os.getenv("COOKIE_SECURE", "true").lower() != "true":
        raise RuntimeError("COOKIE_SECURE must be true in production behind HTTPS.")


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Cache-Control", "no-store" if request.path.startswith("/api/") else "no-cache")
    if request.endpoint == "logout" and request.method == "POST":
        # Do not issue a fresh CSRF token after destroying the session.
        response.delete_cookie(
            "csrf_token", path="/", httponly=False,
            samesite="Lax", secure=app.config["SESSION_COOKIE_SECURE"],
        )
        return response
    csrf_token = session.get("csrf_token")
    if not csrf_token:
        csrf_token = secrets.token_urlsafe(32)
        session["csrf_token"] = csrf_token
    response.set_cookie(
        "csrf_token", csrf_token,
        secure=app.config["SESSION_COOKIE_SECURE"],
        httponly=False, samesite="Lax", path="/",
    )
    return response


@app.before_request
def attach_request_id():
    g.request_id = uuid.uuid4().hex


@app.before_request
def protect_api_from_csrf():
    if request.path.startswith("/api/") and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        expected = session.get("csrf_token", "")
        supplied = request.headers.get("X-CSRF-Token", "")
        if not expected or not supplied or not hmac.compare_digest(expected, supplied):
            return jsonify({"success": False, "message": "Your request could not be verified. Refresh the page and try again."}), 403


@app.errorhandler(404)
def handle_not_found(error):
    if request.path.startswith("/api/"):
        return jsonify({"success": False, "message": "API endpoint not found."}), 404
    return error


@app.errorhandler(500)
def handle_internal_error(error):
    request_id = getattr(g, "request_id", "unavailable")
    if APP_ENV != "production":
        app.logger.error("Unhandled application error request_id=%s route=%s", request_id, request.path,
                         exc_info=(type(error), error, error.__traceback__))
    else:
        app.logger.error("Unhandled application error request_id=%s route=%s type=%s",
                         request_id, request.path, type(error).__name__)
    if request.path.startswith("/api/"):
        return jsonify({"success": False, "error": {
            "code": "INTERNAL_SERVER_ERROR",
            "message": "The requested operation could not be completed.",
            "request_id": request_id,
        }, "message": "The requested operation could not be completed."}), 500
    return "An internal server error occurred.", 500


@app.errorhandler(413)
def handle_request_too_large(_error):
    return jsonify({"success": False, "message": "The upload is too large. Choose files that are 50 MB or smaller."}), 413

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv(
        "COOKIE_SECURE", "true" if APP_ENV == "production" else "false"
    ).lower() == "true",
    PERMANENT_SESSION_LIFETIME=timedelta(days=30)
)

OTP_EXPIRY_MINUTES = 5
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_SECONDS = 60


# ==================================================
# AI INTENT MODEL - VERSION 2
# ==================================================

MODEL_DIR = PROJECT_DIR / "AI_ML_LAB" / "models"

model_data = np.load(MODEL_DIR / "intent_model_v2.npz")

W1 = model_data["W1"]
b1 = model_data["b1"]
W2 = model_data["W2"]
b2 = model_data["b2"]

vectorizer = joblib.load(
    MODEL_DIR / "tfidf_vectorizer_v2.joblib"
)

with open(
    MODEL_DIR / "labels_v2.json",
    "r",
    encoding="utf-8"
) as file:
    label_to_index = json.load(file)

index_to_label = {
    int(index): label
    for label, index in label_to_index.items()
}
INTENT_MINIMUM_MARGIN = float(os.getenv("INTENT_MINIMUM_MARGIN", "0.03"))

if vectorizer.transform(["model check"]).shape[1] != W1.shape[0]:
    raise RuntimeError(
        "ML model and vectorizer dimensions do not match."
    )

if W1.shape[1] != W2.shape[0]:
    raise RuntimeError(
        "ML neural network dimensions are invalid."
    )

if W2.shape[1] != len(index_to_label):
    raise RuntimeError(
        "ML model output and intent labels do not match."
    )


# ==================================================
# LOCAL QWEN CONFIGURATION
# ==================================================

LLM_URL = os.getenv(
    "LOCAL_LLM_URL",
    "http://127.0.0.1:9931/v1/chat/completions"
)
LLM_API_KEY = os.getenv("LOCAL_LLM_API_KEY", "").strip()

LLM_MODEL = os.getenv(
    "LOCAL_LLM_MODEL",
    "Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M"
)


# ==================================================
# GENERAL HELPERS
# ==================================================

def hash_otp(otp):
    return hashlib.sha256(str(otp).encode()).hexdigest()


def valid_email(email):
    pattern = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
    return bool(re.match(pattern, email or ""))


def record_security_event(tenant_id, user_id, event_type, severity, description):
    """Best-effort security telemetry; never store credentials or tokens."""
    if not tenant_id:
        return
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    INSERT INTO security_events
                        (tenant_id, user_id, event_type, severity, description, ip_address)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """, (tenant_id, user_id, event_type, severity,
                      description[:500], request.remote_addr or None))
    except Exception:
        app.logger.exception("Could not record security telemetry")


def login_identity_hash(email):
    return hmac.new(
        app.secret_key.encode("utf-8"),
        email.strip().lower().encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def register_login_failure(identity_hash):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                INSERT INTO login_attempts (identity_hash, remote_ip)
                VALUES (%s, %s)
            """, (identity_hash, request.remote_addr or None))
            cursor.execute("DELETE FROM login_attempts WHERE created_at < NOW() - INTERVAL '30 days'")


def get_request_data():
    return request.get_json(silent=True) or {}


def account_status_message(status):
    messages = {
        "pending_verification": "Please verify your email address.",
        "pending_approval": "Your account is waiting for Super Admin approval.",
        "rejected": "Your registration request was rejected.",
        "suspended": "Your account has been suspended."
    }

    return messages.get(
        status,
        "Your account is not active."
    )


def slugify_company_name(company_name):
    slug = re.sub(
        r"[^a-z0-9]+",
        "-",
        company_name.lower()
    ).strip("-")

    if not slug:
        slug = "company"

    return slug[:40]


def get_authenticated_user():
    user_id = session.get("user_id")

    if not user_id:
        return None

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT
                    u.id,
                    u.full_name,
                    u.email,
                    u.role,
                    u.account_status,
                    u.tenant_id,
                    u.requested_company_name,
                    t.company_name,
                    t.status AS tenant_status,
                    u.session_version
                FROM users u
                LEFT JOIN tenants t
                    ON t.id = u.tenant_id
                WHERE u.id = %s
            """, (user_id,))

            row = cursor.fetchone()

    if not row:
        session.clear()
        return None
    if session.get("session_version") is None or session.get("session_version") != row[9]:
        session.clear()
        return None
    return row[:9]


def require_super_admin():
    user = get_authenticated_user()

    if not user:
        return None, (jsonify({
            "success": False,
            "message": "Please log in first."
        }), 401)

    if (
        user[3] != "super_admin"
        or user[4] != "active"
        or user[5] is not None
    ):
        return None, (jsonify({
            "success": False,
            "message": "Super Admin permission required."
        }), 403)

    return user, None


def require_active_workspace():
    user = get_authenticated_user()

    if not user:
        return None, (jsonify({
            "success": False,
            "message": "Please log in first."
        }), 401)

    if user[4] != "active":
        return None, (jsonify({
            "success": False,
            "message": "Your account is not active."
        }), 403)

    if user[3] == "super_admin":
        return user, None

    if user[5] is None or user[8] != "active":
        return None, (jsonify({
            "success": False,
            "message": "Your company workspace is not active."
        }), 403)

    return user, None


def create_company_tenant(cursor, company_name):
    base_slug = slugify_company_name(company_name)
    unique_suffix = secrets.token_hex(4)

    company_slug = f"{base_slug}-{unique_suffix}"

    database_name = (
        f"tenant_{base_slug.replace('-', '_')}_{unique_suffix}"
    )

    cursor.execute("""
        INSERT INTO tenants (
            company_name,
            company_slug,
            database_name,
            status
        )
        VALUES (%s, %s, %s, 'active')
        RETURNING id
    """, (
        company_name,
        company_slug,
        database_name
    ))

    result = cursor.fetchone()

    return result[0]


# ==================================================
# ML CLASSIFIER
# ==================================================

def classify_command(command):
    """Run the trained NumPy neural network intent classifier."""

    if not isinstance(command, str) or not command.strip():
        return "UNKNOWN", 0.0

    X = vectorizer.transform([command]).toarray()

    # A completely out-of-vocabulary request has no evidence for a business intent.
    if not np.any(X):
        return "UNKNOWN", 0.0

    Z1 = np.dot(X, W1) + b1
    A1 = np.maximum(0, Z1)

    Z2 = np.dot(A1, W2) + b2

    exp_Z = np.exp(
        Z2 - np.max(Z2, axis=1, keepdims=True)
    )

    probabilities = exp_Z / np.sum(
        exp_Z,
        axis=1,
        keepdims=True
    )

    ranked = np.argsort(probabilities[0])
    predicted_index = int(ranked[-1])
    margin = float(probabilities[0, ranked[-1]] - probabilities[0, ranked[-2]])

    if margin < INTENT_MINIMUM_MARGIN:
        unknown_index = label_to_index.get("UNKNOWN")
        if unknown_index is not None:
            predicted_index = int(unknown_index)

    intent = index_to_label[predicted_index]

    # Do not treat the classifier's softmax score as a calibrated probability.
    # It is retained for UI diagnostics; unknown/OOV behavior is handled explicitly.

    confidence = float(
        probabilities[0][predicted_index] * 100
    )

    return intent, confidence


def route_workflow_intent(command, model_intent):
    """Apply narrow deterministic overrides for high-impact known workflows.

    This does not pretend the classifier learned these rules; unknown and
    ambiguous requests retain the model's result.
    """
    text = re.sub(r"\s+", " ", (command or "").lower()).strip()
    if re.search(r"\b(email|e-mail|gmail|mail)\b", text) and re.search(
        r"\b(send|write|draft|compose|reply|create)\b", text
    ):
        return "SEND_EMAIL", "rule"
    if re.search(r"\b(job vacancy|job opening|hiring|recruit)\b", text):
        return "CREATE_JOB", "rule"
    if re.search(r"\b(write|create|draft|generate|make)\b", text) and re.search(
        r"\b(content|caption|social post|instagram post|facebook post|tiktok post)\b", text
    ):
        return "CREATE_CONTENT", "rule"
    return model_intent, "model"


# ==================================================
# LOCAL QWEN GENERATION
# ==================================================

def generate_with_qwen(
    command,
    intent,
    platform,
    business_name="",
    extra_details=""
):
    """Generate responses using the local Qwen model."""

    system_prompt = """
You are the intelligent business assistant inside AI Business OS.

You help business owners and employees with:

- Business questions and suggestions
- Social media content ideas
- Marketing strategies
- Captions and promotional writing
- Job vacancy descriptions
- Recruitment guidance
- Business analytics explanations
- Email drafting
- Customer comment reply suggestions
- General business assistance

IMPORTANT RULES:

1. Understand the user's actual request.
2. Answer directly and helpfully.
3. Use professional, natural language.
4. Use the provided business name when relevant.
5. Never invent business addresses, phone numbers,
   prices, discounts, opening hours, dates or offers.
6. Never pretend to access business data that was not provided.
7. Never claim that an email was sent.
8. Never claim that content was published.
9. Never claim that a comment was replied to.
10. Never claim that an external action was completed.
11. If an action is not connected yet, explain that clearly.
12. If the user requests social media content,
    generate ready-to-use content.
13. If the user asks a normal question, answer normally.
14. Do not return internal reasoning.
15. Return a useful response, not just an intent label.
16. Do not invent facts to make an answer look complete.
17. Give substantial answers when the request benefits from explanation.
"""

    user_prompt = f"""
Intent detected by the trained ML model: {intent}

Platform or response type: {platform}

Business name: {business_name or "Not provided"}

Additional business information:
{extra_details or "Not provided"}

User request:
{command}

Respond to the user's request.
"""

    payload = {
        "model": LLM_MODEL,
        "messages": [
            {
                "role": "system",
                "content": system_prompt
            },
            {
                "role": "user",
                "content": user_prompt
            }
        ],
        "temperature": 0.7,
        "max_tokens": 1200
    }

    request_data = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(
        LLM_URL,
        data=request_data,
        headers={
            "Content-Type": "application/json",
            **({"Authorization": f"Bearer {LLM_API_KEY}"} if LLM_API_KEY else {}),
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(
            req,
            timeout=180
        ) as response:

            result = json.loads(
                response.read().decode("utf-8")
            )

        content = (
            result["choices"][0]["message"]["content"].strip()
        )

        if not content:
            raise ValueError(
                "Qwen returned empty content."
            )

        return content

    except Exception:
        app.logger.exception(
            "Local Qwen generation failed."
        )
        raise


# ==================================================
# FRONTEND PAGE ROUTES
# ==================================================

@app.route("/")
def home():
    return send_from_directory(
        FRONTEND_DIR,
        "landing_page.html"
    )


@app.route("/index.html")
def legacy_dashboard_url():
    return redirect("/app" if get_authenticated_user() else "/")


@app.route("/app")
def dashboard_page():
    if not get_authenticated_user():
        return redirect("/login")
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/healthz", methods=["GET"])
def health_check():
    parsed_llm_url = urlparse(LLM_URL)
    ai_transport = "unavailable"
    try:
        with socket.create_connection((parsed_llm_url.hostname, parsed_llm_url.port or (443 if parsed_llm_url.scheme == "https" else 80)), timeout=0.75):
            ai_transport = "reachable"
    except (OSError, TypeError, ValueError):
        pass
    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        return jsonify({"status": "ok", "database": "ok", "intent_model": "loaded",
                        "ai_generation_transport": ai_transport}), 200
    except Exception:
        app.logger.exception("Health check database query failed")
        return jsonify({"status": "degraded", "database": "unavailable", "intent_model": "loaded",
                        "ai_generation_transport": ai_transport}), 503


@app.route("/login")
def login_page():
    return send_from_directory(
        FRONTEND_DIR,
        "login.html"
    )


@app.route("/signup")
def signup_page():
    return send_from_directory(
        FRONTEND_DIR,
        "signup.html"
    )


@app.route("/verify-otp")
def verify_otp_page():
    return send_from_directory(
        FRONTEND_DIR,
        "verify-otp.html"
    )


@app.route("/forgot-password")
def forgot_password_page():
    return send_from_directory(
        FRONTEND_DIR,
        "forgot-password.html"
    )


@app.route("/approval-pending")
def approval_pending_page():
    return send_from_directory(
        FRONTEND_DIR,
        "approval-pending.html"
    )


# ==================================================
# 1. USER REGISTRATION
# ==================================================

@app.route("/api/auth/register", methods=["POST"])
def register():

    data = get_request_data()

    company_name = data.get("company_name", "").strip()
    email_value = data.get("email", "")
    password = data.get("password", "")
    if not isinstance(email_value, str) or not isinstance(password, str):
        return jsonify({"success": False, "message": "Enter a valid email and password."}), 400
    email = email_value.strip().lower()
    confirm_password = data.get("confirm_password", "")

    full_name = company_name[:150]

    if not all([
        company_name,
        email,
        password,
        confirm_password
    ]):
        return jsonify({
            "success": False,
            "message": "Please complete all required fields."
        }), 400

    if len(company_name) > 200:
        return jsonify({
            "success": False,
            "message": "Company name must be 200 characters or fewer."
        }), 400

    if not valid_email(email):
        return jsonify({
            "success": False,
            "message": "Please enter a valid email address."
        }), 400

    if password != confirm_password:
        return jsonify({
            "success": False,
            "message": "Passwords do not match."
        }), 400

    if len(password) < 8:
        return jsonify({
            "success": False,
            "message": "Password must contain at least 8 characters."
        }), 400

    password_hash = generate_password_hash(password)

    otp = str(generate_otp())
    otp_hash = hash_otp(otp)

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(
        minutes=OTP_EXPIRY_MINUTES
    )

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT id
                    FROM users
                    WHERE email = %s
                """, (email,))

                if cursor.fetchone():
                    return jsonify({
                        "success": False,
                        "message": "An account with this email already exists."
                    }), 409

                cursor.execute("""
                    SELECT id
                    FROM pending_users
                    WHERE email = %s
                """, (email,))

                existing_pending = cursor.fetchone()

                if existing_pending:

                    cursor.execute("""
                        UPDATE pending_users
                        SET
                            full_name = %s,
                            company_name = %s,
                            password_hash = %s,
                            otp_hash = %s,
                            expires_at = %s,
                            attempts = 0,
                            last_sent_at = %s
                        WHERE email = %s
                    """, (
                        full_name,
                        company_name,
                        password_hash,
                        otp_hash,
                        expires_at,
                        now,
                        email
                    ))

                else:

                    cursor.execute("""
                        INSERT INTO pending_users (
                            full_name,
                            email,
                            password_hash,
                            otp_hash,
                            expires_at,
                            attempts,
                            last_sent_at,
                            company_name
                        )
                        VALUES (%s, %s, %s, %s, %s, 0, %s, %s)
                    """, (
                        full_name,
                        email,
                        password_hash,
                        otp_hash,
                        expires_at,
                        now,
                        company_name
                    ))

        email_sent = send_otp(email, otp)

        if email_sent is False:

            with get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("""
                        DELETE FROM pending_users
                        WHERE email = %s
                    """, (email,))

            return jsonify({
                "success": False,
                "message": "Unable to send verification email. Please try again."
            }), 500

        return jsonify({
            "success": True,
            "message": "Verification code sent to your email."
        }), 200

    except Exception:
        app.logger.exception("Registration error")

        return jsonify({
            "success": False,
            "message": "Registration failed. Please try again."
        }), 500


# ==================================================
# 2. VERIFY REGISTRATION OTP
# ==================================================

@app.route("/api/auth/verify-otp", methods=["POST"])
def verify_email():

    data = get_request_data()

    email = data.get("email", "").strip().lower()
    otp = str(data.get("otp", "")).strip()

    if not email or not re.fullmatch(r"\d{6}", otp):
        return jsonify({
            "success": False,
            "message": "Enter a valid six-digit verification code."
        }), 400

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT
                        id,
                        full_name,
                        email,
                        password_hash,
                        otp_hash,
                        expires_at,
                        attempts,
                        company_name
                    FROM pending_users
                    WHERE email = %s
                    FOR UPDATE
                """, (email,))

                pending = cursor.fetchone()

                if not pending:
                    return jsonify({
                        "success": False,
                        "message": "Registration request not found. Please register again."
                    }), 404

                (
                    pending_id,
                    full_name,
                    pending_email,
                    password_hash,
                    stored_otp_hash,
                    expires_at,
                    attempts,
                    company_name
                ) = pending

                if attempts >= OTP_MAX_ATTEMPTS:
                    return jsonify({
                        "success": False,
                        "message": "Too many incorrect attempts. Request a new code."
                    }), 429

                if datetime.now(timezone.utc) > expires_at:
                    return jsonify({
                        "success": False,
                        "message": "Verification code expired. Request a new code."
                    }), 400

                otp_valid = hmac.compare_digest(
                    stored_otp_hash,
                    hash_otp(otp)
                )

                cursor.execute("""
                    INSERT INTO otp_attempts (
                        email,
                        successful
                    )
                    VALUES (%s, %s)
                """, (email, otp_valid))

                if not otp_valid:

                    cursor.execute("""
                        UPDATE pending_users
                        SET attempts = attempts + 1
                        WHERE id = %s
                    """, (pending_id,))

                    return jsonify({
                        "success": False,
                        "message": "Incorrect verification code."
                    }), 400

                cursor.execute("""
                    SELECT id
                    FROM tenants
                    WHERE LOWER(company_name) = LOWER(%s)
                      AND status = 'active'
                    LIMIT 1
                """, (company_name,))

                existing_tenant = cursor.fetchone()

                if existing_tenant:
                    tenant_id = existing_tenant[0]
                    request_type = "existing_company"
                else:
                    tenant_id = None
                    request_type = "new_company"

                cursor.execute("""
                    INSERT INTO users (
                        full_name,
                        email,
                        password_hash,
                        email_verified_at,
                        role,
                        account_status,
                        tenant_id,
                        requested_company_name
                    )
                    VALUES (
                        %s,
                        %s,
                        %s,
                        NOW(),
                        'employee',
                        'pending_approval',
                        %s,
                        %s
                    )
                    RETURNING id
                """, (
                    full_name,
                    pending_email,
                    password_hash,
                    tenant_id,
                    company_name
                ))

                user_id = cursor.fetchone()[0]

                cursor.execute("""
                    INSERT INTO approval_requests (
                        user_id,
                        requested_company_name,
                        tenant_id,
                        request_type,
                        status
                    )
                    VALUES (%s, %s, %s, %s, 'pending')
                """, (
                    user_id,
                    company_name,
                    tenant_id,
                    request_type
                ))

                cursor.execute("""
                    DELETE FROM pending_users
                    WHERE id = %s
                """, (pending_id,))

        session.clear()

        return jsonify({
            "success": True,
            "account_status": "pending_approval",
            "message": "Email verified. Your account is now waiting for Super Admin approval."
        }), 200

    except Exception:
        app.logger.exception("Email verification error")

        return jsonify({
            "success": False,
            "message": "Email verification failed. Please try again."
        }), 500


# ==================================================
# 3. RESEND REGISTRATION OTP
# ==================================================

@app.route("/api/auth/resend-otp", methods=["POST"])
def resend_otp():

    data = get_request_data()

    email = data.get("email", "").strip().lower()

    if not valid_email(email):
        return jsonify({
            "success": False,
            "message": "Enter a valid email address."
        }), 400

    try:
        otp = str(generate_otp())

        now = datetime.now(timezone.utc)

        expires_at = now + timedelta(
            minutes=OTP_EXPIRY_MINUTES
        )

        with get_connection() as connection:
            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT last_sent_at
                    FROM pending_users
                    WHERE email = %s
                """, (email,))

                pending = cursor.fetchone()

                if not pending:
                    return jsonify({
                        "success": False,
                        "message": "Registration request not found."
                    }), 404

                last_sent_at = pending[0]

                elapsed = (
                    now - last_sent_at
                ).total_seconds()

                if elapsed < OTP_RESEND_SECONDS:
                    remaining = int(
                        OTP_RESEND_SECONDS - elapsed
                    ) + 1

                    return jsonify({
                        "success": False,
                        "message": f"Please wait {remaining} seconds before requesting another code."
                    }), 429

                cursor.execute("""
                    UPDATE pending_users
                    SET
                        otp_hash = %s,
                        expires_at = %s,
                        attempts = 0,
                        last_sent_at = %s
                    WHERE email = %s
                """, (
                    hash_otp(otp),
                    expires_at,
                    now,
                    email
                ))

        email_sent = send_otp(email, otp)

        if email_sent is False:
            return jsonify({
                "success": False,
                "message": "Unable to send verification code."
            }), 500

        return jsonify({
            "success": True,
            "message": "A new verification code has been sent."
        }), 200

    except Exception:
        app.logger.exception("Resend OTP error")

        return jsonify({
            "success": False,
            "message": "Unable to resend verification code."
        }), 500


# ==================================================
# 4. LOGIN
# ==================================================

@app.route("/api/auth/login", methods=["POST"])
def login():

    data = get_request_data()

    email_value = data.get("email", "")
    password = data.get("password", "")
    if not isinstance(email_value, str) or not isinstance(password, str):
        return jsonify({"success": False, "message": "Enter a valid email and password."}), 400
    email = email_value.strip().lower()
    remember = bool(data.get("remember", False))

    if not email or not password:
        return jsonify({
            "success": False,
            "message": "Enter your email and password."
        }), 400

    try:
        identity_hash = login_identity_hash(email)
        with get_connection() as connection:
            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT
                        COUNT(*) FILTER (WHERE identity_hash = %s),
                        COUNT(*) FILTER (WHERE remote_ip = %s)
                    FROM login_attempts
                    WHERE created_at >= NOW() - INTERVAL '15 minutes'
                """, (identity_hash, request.remote_addr or None))
                email_failures, ip_failures = cursor.fetchone()
                if email_failures >= 10 or ip_failures >= 60:
                    return jsonify({
                        "success": False,
                        "message": "Too many login attempts. Wait a while and try again."
                    }), 429

                cursor.execute("""
                    SELECT
                        u.id,
                        u.full_name,
                        u.email,
                        u.password_hash,
                        u.role,
                        u.account_status,
                        u.tenant_id,
                        t.status,
                        u.session_version
                    FROM users u
                    LEFT JOIN tenants t
                        ON t.id = u.tenant_id
                    WHERE u.email = %s
                """, (email,))

                user = cursor.fetchone()

        if not user:
            register_login_failure(identity_hash)
            return jsonify({
                "success": False,
                "message": "Invalid email or password."
            }), 401

        (
            user_id,
            full_name,
            user_email,
            password_hash,
            role,
            account_status,
            tenant_id,
            tenant_status,
            session_version
        ) = user

        if not check_password_hash(password_hash, password):
            register_login_failure(identity_hash)
            record_security_event(
                tenant_id, user_id, "login_failed", "medium",
                "A login attempt used an incorrect password.",
            )
            return jsonify({
                "success": False,
                "message": "Invalid email or password."
            }), 401

        if account_status != "active":
            return jsonify({
                "success": False,
                "account_status": account_status,
                "message": account_status_message(account_status)
            }), 403

        if role == "super_admin":

            if tenant_id is not None:
                return jsonify({
                    "success": False,
                    "message": "Invalid Super Admin account configuration."
                }), 403

        elif role in ("tenant_admin", "employee"):

            if tenant_id is None or tenant_status != "active":
                return jsonify({
                    "success": False,
                    "message": "Your company workspace is not active."
                }), 403

        else:
            return jsonify({
                "success": False,
                "message": "Your account role is not valid."
            }), 403

        session.clear()

        session["user_id"] = user_id
        session["email"] = user_email
        session["session_version"] = session_version
        session.permanent = remember
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM login_attempts WHERE identity_hash = %s", (identity_hash,))
                cursor.execute("UPDATE users SET last_login_at=NOW(), updated_at=NOW() WHERE id=%s", (user_id,))
        record_security_event(
            tenant_id, user_id, "login_success", "info",
            "User signed in successfully.",
        )

        return jsonify({
            "success": True,
            "message": "Login successful.",
            "role": role
        }), 200

    except Exception:
        app.logger.exception("Login error")

        return jsonify({
            "success": False,
            "message": "Unable to log in. Please try again."
        }), 500


# ==================================================
# 5. CURRENT LOGGED-IN USER
# ==================================================

@app.route("/api/auth/me", methods=["GET"])
def current_user():

    user = get_authenticated_user()

    if not user:
        return jsonify({
            "success": False,
            "message": "Not logged in."
        }), 401

    (
        user_id,
        full_name,
        email,
        role,
        account_status,
        tenant_id,
        requested_company_name,
        company_name,
        tenant_status
    ) = user

    if account_status != "active":
        session.clear()

        return jsonify({
            "success": False,
            "message": account_status_message(account_status)
        }), 403

    if role != "super_admin":
        if tenant_id is None or tenant_status != "active":
            session.clear()

            return jsonify({
                "success": False,
                "message": "Your company workspace is not active."
            }), 403

    return jsonify({
        "success": True,
        "user": {
            "id": user_id,
            "full_name": full_name,
            "email": email,
            "role": role,
            "account_status": account_status,
            "tenant_id": tenant_id,
            "company_name": company_name or requested_company_name,
            "permissions": {
                "gmail_compose": role == "tenant_admin" or user_can_compose_company_email(user)
            }
        }
    }), 200


# ==================================================
# 6. LOGOUT
# ==================================================

@app.route("/api/auth/logout", methods=["POST"])
def logout():
    user_id = session.get("user_id")
    if user_id:
        # Rotate the server-side session version so a stolen or retained
        # session cookie cannot be reused after logout.
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE users SET session_version = session_version + 1, updated_at=NOW() WHERE id=%s",
                    (user_id,),
                )
    session.clear()
    response = jsonify({
        "success": True,
        "message": "Logged out successfully."
    })
    response.delete_cookie(
        app.config.get("SESSION_COOKIE_NAME", "session"),
        path="/", httponly=True,
        samesite="Lax", secure=app.config["SESSION_COOKIE_SECURE"],
    )
    return response, 200


# ==================================================
# 7. FORGOT PASSWORD
# ==================================================

@app.route("/api/auth/forgot-password", methods=["POST"])
def forgot_password():

    data = get_request_data()

    email = data.get("email", "").strip().lower()

    if not valid_email(email):
        return jsonify({
            "success": False,
            "message": "Enter a valid email address."
        }), 400

    generic_message = (
        "If an account exists with this email, "
        "a password reset code has been sent."
    )

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT id
                    FROM users
                    WHERE email = %s
                """, (email,))

                user = cursor.fetchone()

                if not user:
                    return jsonify({
                        "success": True,
                        "message": generic_message
                    }), 200

                otp = str(generate_otp())

                now = datetime.now(timezone.utc)

                expires_at = now + timedelta(
                    minutes=OTP_EXPIRY_MINUTES
                )

                cursor.execute("""
                    INSERT INTO password_reset_otps (
                        email,
                        otp_hash,
                        expires_at,
                        attempts,
                        last_sent_at
                    )
                    VALUES (%s, %s, %s, 0, %s)
                    ON CONFLICT (email)
                    DO UPDATE SET
                        otp_hash = EXCLUDED.otp_hash,
                        expires_at = EXCLUDED.expires_at,
                        attempts = 0,
                        last_sent_at = EXCLUDED.last_sent_at
                """, (
                    email,
                    hash_otp(otp),
                    expires_at,
                    now
                ))

        email_sent = send_otp(email, otp)

        if email_sent is False:
            return jsonify({
                "success": False,
                "message": "Unable to send password reset code."
            }), 500

        return jsonify({
            "success": True,
            "message": generic_message
        }), 200

    except Exception:
        app.logger.exception("Forgot password error")

        return jsonify({
            "success": False,
            "message": "Unable to process password reset."
        }), 500


# ==================================================
# 8. RESEND PASSWORD RESET OTP
# ==================================================

@app.route("/api/auth/resend-password-reset-otp", methods=["POST"])
def resend_password_reset_otp():

    data = get_request_data()

    email = data.get("email", "").strip().lower()

    if not valid_email(email):
        return jsonify({
            "success": False,
            "message": "Enter a valid email address."
        }), 400

    try:
        otp = str(generate_otp())

        now = datetime.now(timezone.utc)

        expires_at = now + timedelta(
            minutes=OTP_EXPIRY_MINUTES
        )

        with get_connection() as connection:
            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT last_sent_at
                    FROM password_reset_otps
                    WHERE email = %s
                """, (email,))

                existing = cursor.fetchone()

                if not existing:
                    return jsonify({
                        "success": False,
                        "message": "Request a password reset code first."
                    }), 404

                elapsed = (
                    now - existing[0]
                ).total_seconds()

                if elapsed < OTP_RESEND_SECONDS:
                    remaining = int(
                        OTP_RESEND_SECONDS - elapsed
                    ) + 1

                    return jsonify({
                        "success": False,
                        "message": f"Please wait {remaining} seconds."
                    }), 429

                cursor.execute("""
                    UPDATE password_reset_otps
                    SET
                        otp_hash = %s,
                        expires_at = %s,
                        attempts = 0,
                        last_sent_at = %s
                    WHERE email = %s
                """, (
                    hash_otp(otp),
                    expires_at,
                    now,
                    email
                ))

        email_sent = send_otp(email, otp)

        if email_sent is False:
            return jsonify({
                "success": False,
                "message": "Unable to send reset code."
            }), 500

        return jsonify({
            "success": True,
            "message": "A new password reset code has been sent."
        }), 200

    except Exception:
        app.logger.exception("Password reset resend error")

        return jsonify({
            "success": False,
            "message": "Unable to resend password reset code."
        }), 500


# ==================================================
# 9. VERIFY PASSWORD RESET OTP
# ==================================================

@app.route("/api/auth/verify-password-reset-otp", methods=["POST"])
def verify_password_reset_otp():

    data = get_request_data()

    email = data.get("email", "").strip().lower()
    otp = str(data.get("otp", "")).strip()

    if not email or not re.fullmatch(r"\d{6}", otp):
        return jsonify({
            "success": False,
            "message": "Enter your email and six-digit code."
        }), 400

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT
                        otp_hash,
                        expires_at,
                        attempts
                    FROM password_reset_otps
                    WHERE email = %s
                    FOR UPDATE
                """, (email,))

                record = cursor.fetchone()

                if not record:
                    return jsonify({
                        "success": False,
                        "message": "Password reset request not found."
                    }), 404

                stored_hash, expires_at, attempts = record

                if attempts >= OTP_MAX_ATTEMPTS:
                    return jsonify({
                        "success": False,
                        "message": "Too many incorrect attempts. Request a new code."
                    }), 429

                if datetime.now(timezone.utc) > expires_at:
                    return jsonify({
                        "success": False,
                        "message": "Reset code expired."
                    }), 400

                if not hmac.compare_digest(
                    stored_hash,
                    hash_otp(otp)
                ):

                    cursor.execute("""
                        UPDATE password_reset_otps
                        SET attempts = attempts + 1
                        WHERE email = %s
                    """, (email,))

                    return jsonify({
                        "success": False,
                        "message": "Incorrect reset code."
                    }), 400

        session["password_reset_email"] = email

        return jsonify({
            "success": True,
            "message": "Code verified. You can now set a new password."
        }), 200

    except Exception:
        app.logger.exception(
            "Password reset verification error"
        )

        return jsonify({
            "success": False,
            "message": "Unable to verify reset code."
        }), 500


# ==================================================
# 10. RESET PASSWORD
# ==================================================

@app.route("/api/auth/reset-password", methods=["POST"])
def reset_password():

    email = session.get("password_reset_email")

    if not email:
        return jsonify({
            "success": False,
            "message": "Verify your password reset code first."
        }), 401

    data = get_request_data()

    password = data.get("password", "")
    confirm_password = data.get("confirm_password", "")

    if not password or not confirm_password:
        return jsonify({
            "success": False,
            "message": "Enter and confirm your new password."
        }), 400

    if password != confirm_password:
        return jsonify({
            "success": False,
            "message": "Passwords do not match."
        }), 400

    if len(password) < 8:
        return jsonify({
            "success": False,
            "message": "Password must contain at least 8 characters."
        }), 400

    try:
        password_hash = generate_password_hash(password)

        with get_connection() as connection:
            with connection.cursor() as cursor:

                cursor.execute("""
                    UPDATE users
                    SET
                        password_hash = %s,
                        session_version = session_version + 1,
                        updated_at = NOW()
                    WHERE email = %s
                """, (
                    password_hash,
                    email
                ))

                cursor.execute("""
                    DELETE FROM password_reset_otps
                    WHERE email = %s
                """, (email,))

        session.pop("password_reset_email", None)

        return jsonify({
            "success": True,
            "message": "Password changed successfully."
        }), 200

    except Exception:
        app.logger.exception("Password reset error")

        return jsonify({
            "success": False,
            "message": "Unable to reset password."
        }), 500


# ==================================================
# SUPER ADMIN: VIEW PENDING APPROVAL REQUESTS
# ==================================================

@app.route("/api/admin/approval-requests", methods=["GET"])
def get_approval_requests():

    admin, error_response = require_super_admin()

    if error_response:
        return error_response

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT
                        ar.id,
                        ar.user_id,
                        u.full_name,
                        u.email,
                        ar.requested_company_name,
                        ar.request_type,
                        ar.tenant_id,
                        ar.status,
                        ar.created_at
                    FROM approval_requests ar
                    JOIN users u
                        ON u.id = ar.user_id
                    ORDER BY ar.created_at DESC
                    LIMIT 500
                """)

                rows = cursor.fetchall()

        requests_list = []

        for row in rows:
            requests_list.append({
                "id": row[0],
                "user_id": row[1],
                "full_name": row[2],
                "email": row[3],
                "company_name": row[4],
                "request_type": row[5],
                "tenant_id": row[6],
                "status": row[7],
                "created_at": (
                    row[8].isoformat() if row[8] else None
                )
            })

        return jsonify({
            "success": True,
            "requests": requests_list
        }), 200

    except Exception:
        app.logger.exception(
            "Approval request retrieval error"
        )

        return jsonify({
            "success": False,
            "message": "Unable to retrieve approval requests."
        }), 500


# ==================================================
# SUPER ADMIN: APPROVE REGISTRATION
# ==================================================

@app.route(
    "/api/admin/approval-requests/<int:request_id>/approve",
    methods=["POST"]
)
def approve_registration(request_id):

    admin, error_response = require_super_admin()

    if error_response:
        return error_response

    data = get_request_data()
    review_note = data.get("review_note", "").strip()

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT
                        ar.user_id,
                        ar.requested_company_name,
                        ar.tenant_id,
                        ar.request_type,
                        ar.status
                    FROM approval_requests ar
                    WHERE ar.id = %s
                    FOR UPDATE
                """, (request_id,))

                approval = cursor.fetchone()

                if not approval:
                    return jsonify({
                        "success": False,
                        "message": "Approval request not found."
                    }), 404

                (
                    user_id,
                    company_name,
                    tenant_id,
                    request_type,
                    status
                ) = approval

                if status != "pending":
                    return jsonify({
                        "success": False,
                        "message": "This request has already been reviewed."
                    }), 409

                cursor.execute("""
                    SELECT account_status
                    FROM users
                    WHERE id = %s
                    FOR UPDATE
                """, (user_id,))

                user_record = cursor.fetchone()

                if not user_record:
                    return jsonify({
                        "success": False,
                        "message": "Applicant account not found."
                    }), 404

                if user_record[0] != "pending_approval":
                    return jsonify({
                        "success": False,
                        "message": "Applicant account is not awaiting approval."
                    }), 409

                if request_type == "new_company":

                    cursor.execute("""
                        SELECT id
                        FROM tenants
                        WHERE LOWER(company_name) = LOWER(%s)
                          AND status = 'active'
                        LIMIT 1
                    """, (company_name,))

                    duplicate_tenant = cursor.fetchone()

                    if duplicate_tenant:
                        return jsonify({
                            "success": False,
                            "message": "A company with this name is already active. Review this request before approving it."
                        }), 409

                    tenant_id = create_company_tenant(
                        cursor,
                        company_name
                    )

                    applicant_role = "tenant_admin"

                elif request_type == "existing_company":

                    if tenant_id is None:
                        return jsonify({
                            "success": False,
                            "message": "Existing company request has no tenant assigned."
                        }), 400

                    cursor.execute("""
                        SELECT id
                        FROM tenants
                        WHERE id = %s
                          AND status = 'active'
                    """, (tenant_id,))

                    if not cursor.fetchone():
                        return jsonify({
                            "success": False,
                            "message": "The requested company is no longer active."
                        }), 409

                    applicant_role = "employee"

                else:
                    return jsonify({
                        "success": False,
                        "message": "Unknown approval request type."
                    }), 400

                cursor.execute("""
                    UPDATE users
                    SET
                        role = %s,
                        tenant_id = %s,
                        account_status = 'active',
                        session_version = session_version + 1,
                        approved_by = %s,
                        approved_at = NOW(),
                        updated_at = NOW()
                    WHERE id = %s
                """, (
                    applicant_role,
                    tenant_id,
                    admin[0],
                    user_id
                ))

                if applicant_role == "employee":
                    cursor.execute("SELECT full_name, email FROM users WHERE id = %s", (user_id,))
                    employee_user = cursor.fetchone()
                    cursor.execute("""
                        INSERT INTO employees
                            (tenant_id, user_id, full_name, email, position, department, employment_type)
                        VALUES (%s, %s, %s, %s, 'Employee', 'Unassigned', 'full_time')
                        ON CONFLICT (tenant_id, email) DO UPDATE
                        SET user_id = EXCLUDED.user_id, full_name = EXCLUDED.full_name,
                            status = 'active', updated_at = NOW()
                    """, (tenant_id, user_id, employee_user[0], employee_user[1]))

                cursor.execute("""
                    UPDATE approval_requests
                    SET
                        status = 'approved',
                        tenant_id = %s,
                        reviewed_by = %s,
                        reviewed_at = NOW(),
                        review_note = %s
                    WHERE id = %s
                """, (
                    tenant_id,
                    admin[0],
                    review_note or None,
                    request_id
                ))

        return jsonify({
            "success": True,
            "message": "Registration approved successfully.",
            "role": applicant_role,
            "tenant_id": tenant_id
        }), 200

    except Exception:
        app.logger.exception(
            "Registration approval error"
        )

        return jsonify({
            "success": False,
            "message": "Unable to approve registration."
        }), 500


# ==================================================
# SUPER ADMIN: REJECT REGISTRATION
# ==================================================

@app.route(
    "/api/admin/approval-requests/<int:request_id>/reject",
    methods=["POST"]
)
def reject_registration(request_id):

    admin, error_response = require_super_admin()

    if error_response:
        return error_response

    data = get_request_data()
    review_note = data.get("review_note", "").strip()

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:

                cursor.execute("""
                    SELECT user_id, status
                    FROM approval_requests
                    WHERE id = %s
                    FOR UPDATE
                """, (request_id,))

                approval = cursor.fetchone()

                if not approval:
                    return jsonify({
                        "success": False,
                        "message": "Approval request not found."
                    }), 404

                user_id, status = approval

                if status != "pending":
                    return jsonify({
                        "success": False,
                        "message": "This request has already been reviewed."
                    }), 409

                cursor.execute("""
                    UPDATE users
                    SET
                        account_status = 'rejected',
                        approved_by = %s,
                        approved_at = NOW(),
                        updated_at = NOW()
                    WHERE id = %s
                      AND account_status = 'pending_approval'
                """, (
                    admin[0],
                    user_id
                ))

                cursor.execute("""
                    UPDATE approval_requests
                    SET
                        status = 'rejected',
                        reviewed_by = %s,
                        reviewed_at = NOW(),
                        review_note = %s
                    WHERE id = %s
                """, (
                    admin[0],
                    review_note or None,
                    request_id
                ))

        return jsonify({
            "success": True,
            "message": "Registration request rejected."
        }), 200

    except Exception:
        app.logger.exception(
            "Registration rejection error"
        )

        return jsonify({
            "success": False,
            "message": "Unable to reject registration."
        }), 500


@app.route("/api/admin/dashboard", methods=["GET"])
def admin_dashboard_summary():
    admin, error = require_super_admin()
    if error:
        return error
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM tenants")
            total_tenants = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM tenants WHERE status = 'active'")
            active_tenants = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM approval_requests WHERE status = 'pending'")
            pending = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM users")
            total_users = cursor.fetchone()[0]
    return jsonify({"success": True, "stats": {
        "total_tenants": total_tenants,
        "active_tenants": active_tenants,
        "pending_tenants": pending,
        "total_users": total_users,
    }})


@app.route("/api/admin/tenants", methods=["GET"])
def admin_list_tenants():
    admin, error = require_super_admin()
    if error:
        return error
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT id, company_name, status, created_at
                FROM tenants ORDER BY created_at DESC
            """)
            rows = cursor.fetchall()
    return jsonify({"success": True, "tenants": [{
        "id": row[0], "company_name": row[1], "status": row[2],
        "created_at": row[3].isoformat() if row[3] else None,
    } for row in rows]})


@app.route("/api/admin/users", methods=["GET"])
def admin_list_users():
    admin, error = require_super_admin()
    if error:
        return error
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT u.id, u.full_name, u.email, t.company_name,
                       u.role, u.account_status
                FROM users u LEFT JOIN tenants t ON t.id = u.tenant_id
                ORDER BY u.created_at DESC
                LIMIT 1000
            """)
            rows = cursor.fetchall()
    return jsonify({"success": True, "users": [{
        "id": row[0], "full_name": row[1], "email": row[2],
        "company_name": row[3], "role": row[4], "account_status": row[5],
    } for row in rows]})


@app.route("/api/admin/users/<int:target_user_id>", methods=["PATCH"])
def admin_update_user(target_user_id):
    admin, error = require_super_admin()
    if error:
        return error
    status = get_request_data().get("account_status")
    if status not in {"active", "suspended"}:
        return jsonify({"success": False, "message": "Only active or suspended account status is supported."}), 400
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT role FROM users WHERE id = %s FOR UPDATE", (target_user_id,))
            target = cursor.fetchone()
            if not target:
                return jsonify({"success": False, "message": "User not found."}), 404
            if target[0] == "super_admin" or target_user_id == admin[0]:
                return jsonify({"success": False, "message": "Super Admin accounts cannot be changed here."}), 403
            cursor.execute("UPDATE users SET account_status = %s, session_version = session_version + 1, updated_at = NOW() WHERE id = %s", (status, target_user_id))
            cursor.execute("""
                INSERT INTO audit_logs (actor_user_id, actor_role, action, resource_type, resource_id, description)
                VALUES (%s, 'super_admin', 'user.status_changed', 'user', %s, %s)
            """, (admin[0], str(target_user_id), f"Set user account to {status}"))
    return jsonify({"success": True, "message": f"User account set to {status}."})


@app.route("/api/admin/subscriptions", methods=["GET"])
def admin_list_subscriptions():
    admin, error = require_super_admin()
    if error:
        return error
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT t.company_name, sp.plan_name, ts.status,
                       ts.starts_at, ts.ends_at
                FROM tenant_subscriptions ts
                JOIN tenants t ON t.id = ts.tenant_id
                JOIN subscription_plans sp ON sp.id = ts.plan_id
                ORDER BY ts.created_at DESC LIMIT 1000
            """)
            subscriptions = cursor.fetchall()
            cursor.execute("SELECT plan_name, description, price, billing_cycle, max_users FROM subscription_plans ORDER BY price, plan_name")
            plans = cursor.fetchall()
    return jsonify({
        "success": True,
        "subscriptions": [{
            "company": row[0], "plan": row[1], "status": row[2],
            "starts_at": row[3].isoformat() if row[3] else None,
            "ends_at": row[4].isoformat() if row[4] else None,
        } for row in subscriptions],
        "plans": [{"name": row[0], "description": row[1], "price": float(row[2]),
                   "billing_cycle": row[3], "max_users": row[4]} for row in plans],
    })


@app.route("/api/admin/platform-settings", methods=["GET"])
def admin_platform_settings():
    admin, error = require_super_admin()
    if error:
        return error
    # Values are intentionally omitted because platform settings may contain secrets.
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT setting_key, description, updated_at FROM platform_settings ORDER BY setting_key")
            rows = cursor.fetchall()
    return jsonify({"success": True, "settings": [{
        "key": row[0], "description": row[1],
        "updated_at": row[2].isoformat() if row[2] else None,
    } for row in rows]})


@app.route("/api/audit-logs", methods=["GET"])
def list_audit_logs():
    user, error = require_active_workspace()
    if error:
        return error
    try:
        limit = min(200, max(1, int(request.args.get("limit", "100"))))
    except ValueError:
        limit = 100
    with get_connection() as connection:
        with connection.cursor() as cursor:
            if user[3] == "super_admin":
                cursor.execute("""
                    SELECT id, actor_user_id, actor_role, action, resource_type,
                           resource_id, description, created_at
                    FROM audit_logs ORDER BY created_at DESC LIMIT %s
                """, (limit,))
            elif user[3] == "tenant_admin":
                cursor.execute("""
                    SELECT id, actor_user_id, actor_role, action, resource_type,
                           resource_id, description, created_at
                    FROM audit_logs WHERE tenant_id = %s
                    ORDER BY created_at DESC LIMIT %s
                """, (user[5], limit))
            else:
                cursor.execute("""
                    SELECT id, actor_user_id, actor_role, action, resource_type,
                           resource_id, description, created_at
                    FROM audit_logs WHERE tenant_id = %s AND actor_user_id = %s
                    ORDER BY created_at DESC LIMIT %s
                """, (user[5], user[0], limit))
            rows = cursor.fetchall()
    return jsonify({"success": True, "logs": [{
        "id": row[0], "actor_user_id": row[1], "actor_role": row[2],
        "action": row[3], "resource_type": row[4], "resource_id": row[5],
        "description": row[6], "created_at": row[7].isoformat() if row[7] else None,
    } for row in rows]})


@app.route("/api/admin/tenants/<int:tenant_id>", methods=["PATCH"])
def admin_update_tenant(tenant_id):
    admin, error = require_super_admin()
    if error:
        return error
    status = get_request_data().get("status")
    if status not in {"active", "suspended", "disabled"}:
        return jsonify({"success": False, "message": "Choose active, suspended, or disabled."}), 400
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                UPDATE tenants SET status = %s, updated_at = NOW()
                WHERE id = %s RETURNING company_name
            """, (status, tenant_id))
            tenant = cursor.fetchone()
            if not tenant:
                return jsonify({"success": False, "message": "Tenant not found."}), 404
            cursor.execute("UPDATE users SET session_version = session_version + 1 WHERE tenant_id = %s", (tenant_id,))
            cursor.execute("""
                INSERT INTO audit_logs
                    (actor_user_id, actor_role, action, resource_type,
                     resource_id, description)
                VALUES (%s, 'super_admin', 'tenant.status_changed', 'tenant', %s, %s)
            """, (admin[0], str(tenant_id), f"Set {tenant[0]} to {status}"))
    return jsonify({"success": True, "message": f"Tenant set to {status}."})


# ==================================================
# COMPANY EMPLOYEE DIRECTORY
# ==================================================

@app.route("/api/office/employees", methods=["GET"])
def office_employee_directory():
    user, error = require_active_workspace()
    if error:
        return error
    query = str(request.args.get("q") or "").strip()[:100]
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT u.id, u.full_name, u.email,
                       COALESCE(e.department, ''), COALESCE(e.position, ''),
                       u.last_login_at
                FROM users u
                LEFT JOIN employees e ON e.user_id=u.id AND e.tenant_id=u.tenant_id
                WHERE u.tenant_id=%s AND u.account_status='active'
                  AND u.role IN ('tenant_admin','employee')
                  AND (e.id IS NULL OR e.status='active')
                  AND (%s='' OR u.full_name ILIKE %s OR u.email ILIKE %s
                       OR COALESCE(e.department,'') ILIKE %s)
                ORDER BY u.full_name
                LIMIT 500
            """, (user[5], query, f"%{query}%", f"%{query}%", f"%{query}%"))
            rows = cursor.fetchall()
    return jsonify({"success": True, "employees": [{
        "id": row[0], "name": row[1], "email": row[2],
        "department": row[3], "position": row[4],
        "online": bool(row[5] and datetime.now(timezone.utc) - row[5] < timedelta(minutes=15)),
        "last_login_at": row[5].isoformat() if row[5] else None,
    } for row in rows]})


@app.route("/api/office/conversations", methods=["GET", "POST"])
def office_conversations():
    user, error = require_active_workspace()
    if error:
        return error
    if request.method == "POST":
        data = get_request_data()
        kind = str(data.get("kind") or "direct").lower()
        participant_ids = data.get("participant_ids") or []
        title = str(data.get("title") or "").strip()[:160]
        if kind not in {"direct", "group", "company"}:
            return jsonify({"success": False, "message": "Invalid conversation type."}), 400
        if kind == "company" and user[3] not in {"tenant_admin", "super_admin"}:
            return jsonify({"success": False, "message": "Only authorized company roles may create announcements."}), 403
        if kind == "direct" and (not isinstance(participant_ids, list) or len(participant_ids) != 1):
            return jsonify({"success": False, "message": "Choose one employee for a direct conversation."}), 400
        if kind == "group" and (not isinstance(participant_ids, list) or not 1 <= len(participant_ids) <= 100 or not title):
            return jsonify({"success": False, "message": "Enter a group name and at least one participant."}), 400
        try:
            participant_ids = list(dict.fromkeys(int(value) for value in participant_ids))
        except (TypeError, ValueError):
            return jsonify({"success": False, "message": "Participant IDs are invalid."}), 400
        participant_ids = [value for value in participant_ids if value != user[0]]
        with get_connection() as connection:
            with connection.cursor() as cursor:
                if kind == "direct":
                    cursor.execute("""
                        SELECT u.id FROM users u
                        LEFT JOIN employees e ON e.user_id=u.id AND e.tenant_id=u.tenant_id
                        WHERE u.id=%s AND u.tenant_id=%s AND u.account_status='active'
                          AND (e.id IS NULL OR e.status='active')
                    """, (participant_ids[0], user[5]))
                    if not cursor.fetchone():
                        return jsonify({"success": False, "message": "The selected employee is unavailable."}), 404
                    cursor.execute("""
                        SELECT c.id
                        FROM office_conversations c
                        JOIN office_conversation_participants p1 ON p1.conversation_id=c.id AND p1.user_id=%s
                        JOIN office_conversation_participants p2 ON p2.conversation_id=c.id AND p2.user_id=%s
                        WHERE c.tenant_id=%s AND c.kind='direct'
                        LIMIT 1
                    """, (user[0], participant_ids[0], user[5]))
                    existing = cursor.fetchone()
                    if existing:
                        return jsonify({"success": True, "conversation_id": existing[0], "created": False}), 200
                if kind == "company":
                    participant_ids = []
                    cursor.execute("""
                        SELECT u.id FROM users u
                        LEFT JOIN employees e ON e.user_id=u.id AND e.tenant_id=u.tenant_id
                        WHERE u.tenant_id=%s AND u.account_status='active'
                          AND u.role IN ('tenant_admin','employee')
                          AND (e.id IS NULL OR e.status='active')
                    """, (user[5],))
                    participant_ids = [row[0] for row in cursor.fetchall()]
                else:
                    cursor.execute("""
                        SELECT u.id FROM users u
                        LEFT JOIN employees e ON e.user_id=u.id AND e.tenant_id=u.tenant_id
                        WHERE u.tenant_id=%s AND u.id=ANY(%s) AND u.account_status='active'
                          AND (e.id IS NULL OR e.status='active')
                    """, (user[5], participant_ids))
                    participant_ids = [row[0] for row in cursor.fetchall()]
                conversation_id = None
                cursor.execute("""
                    INSERT INTO office_conversations
                        (tenant_id, kind, title, created_by)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id
                """, (user[5], kind, title or ("Company Announcement" if kind == "company" else None), user[0]))
                conversation_id = cursor.fetchone()[0]
                members = list(dict.fromkeys([user[0]] + participant_ids))
                cursor.executemany("""
                    INSERT INTO office_conversation_participants
                        (conversation_id, tenant_id, user_id, role)
                    VALUES (%s, %s, %s, %s)
                """, [(conversation_id, user[5], member,
                       "owner" if member == user[0] else "member") for member in members])
        return jsonify({"success": True, "conversation_id": conversation_id, "created": True}), 201

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT c.id, c.kind, c.title, c.updated_at,
                       (SELECT body FROM office_messages m
                        WHERE m.conversation_id=c.id AND m.deleted_for_everyone=FALSE
                        ORDER BY m.created_at DESC LIMIT 1),
                       (SELECT COUNT(*) FROM office_conversation_participants cp
                        WHERE cp.conversation_id=c.id AND cp.left_at IS NULL)
                FROM office_conversations c
                JOIN office_conversation_participants p
                  ON p.conversation_id=c.id AND p.user_id=%s AND p.left_at IS NULL
                WHERE c.tenant_id=%s
                ORDER BY c.updated_at DESC
                LIMIT 200
            """, (user[0], user[5]))
            rows = cursor.fetchall()
    return jsonify({"success": True, "conversations": [{
        "id": row[0], "kind": row[1], "title": row[2],
        "updated_at": row[3].isoformat(),
        "last_message": row[4], "participant_count": row[5],
    } for row in rows]})


@app.route("/api/office/conversations/<int:conversation_id>/messages", methods=["GET", "POST"])
def office_messages(conversation_id):
    user, error = require_active_workspace()
    if error:
        return error
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT 1 FROM office_conversation_participants
                WHERE conversation_id=%s AND tenant_id=%s AND user_id=%s AND left_at IS NULL
            """, (conversation_id, user[5], user[0]))
            if not cursor.fetchone():
                return jsonify({"success": False, "message": "Conversation not found."}), 404
            if request.method == "POST":
                data = get_request_data()
                body = str(data.get("body") or "").strip()
                reply_to_id = data.get("reply_to_id")
                if not body or len(body) > 10000:
                    return jsonify({"success": False, "message": "Enter a message of 1 to 10000 characters."}), 400
                try:
                    reply_to_id = int(reply_to_id) if reply_to_id not in (None, "") else None
                except (TypeError, ValueError):
                    return jsonify({"success": False, "message": "Invalid reply target."}), 400
                if reply_to_id:
                    cursor.execute("""
                        SELECT 1 FROM office_messages
                        WHERE id=%s AND tenant_id=%s AND conversation_id=%s
                    """, (reply_to_id, user[5], conversation_id))
                    if not cursor.fetchone():
                        return jsonify({"success": False, "message": "Reply target is not in this conversation."}), 400
                cursor.execute("""
                    INSERT INTO office_messages
                        (conversation_id, tenant_id, sender_id, body, reply_to_id)
                    VALUES (%s, %s, %s, %s, %s)
                    RETURNING id, created_at
                """, (conversation_id, user[5], user[0], body, reply_to_id))
                message = cursor.fetchone()
                cursor.execute("""
                    UPDATE office_conversation_participants
                    SET last_read_at=NOW()
                    WHERE conversation_id=%s AND tenant_id=%s AND user_id=%s
                """, (conversation_id, user[5], user[0]))
                cursor.execute("""
                    UPDATE office_conversations SET updated_at=NOW()
                    WHERE id=%s AND tenant_id=%s
                """, (conversation_id, user[5]))
                payload = {
                    "id": message[0], "conversation_id": conversation_id,
                    "sender_id": user[0], "sender_name": user[1],
                    "body": body, "reply_to_id": reply_to_id,
                    "created_at": message[1].isoformat(),
                }
                socketio.emit("office_message", payload, room=f"office:{conversation_id}")
                return jsonify({"success": True, "message": payload}), 201
            cursor.execute("""
                SELECT m.id, m.sender_id, u.full_name, m.body, m.reply_to_id,
                       m.deleted_for_everyone, m.created_at
                FROM office_messages m
                JOIN users u ON u.id=m.sender_id
                WHERE m.conversation_id=%s AND m.tenant_id=%s
                  AND NOT EXISTS (
                      SELECT 1 FROM office_message_deletions d
                      WHERE d.message_id=m.id AND d.user_id=%s
                  )
                ORDER BY m.created_at ASC
                LIMIT 500
            """, (conversation_id, user[5], user[0]))
            rows = cursor.fetchall()
            cursor.execute("""
                UPDATE office_conversation_participants
                SET last_read_at=NOW()
                WHERE conversation_id=%s AND tenant_id=%s AND user_id=%s
            """, (conversation_id, user[5], user[0]))
    return jsonify({"success": True, "messages": [{
        "id": row[0], "sender_id": row[1], "sender_name": row[2],
        "body": None if row[5] else row[3], "reply_to_id": row[4],
        "deleted_for_everyone": row[5], "created_at": row[6].isoformat(),
    } for row in rows]})


@app.route("/api/office/messages/<int:message_id>", methods=["DELETE"])
def delete_office_message(message_id):
    user, error = require_active_workspace()
    if error:
        return error
    data = get_request_data()
    scope = str(data.get("scope") or "me").lower()
    if scope not in {"me", "everyone"}:
        return jsonify({"success": False, "message": "Choose delete for me or delete for everyone."}), 400
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT sender_id, conversation_id
                FROM office_messages
                WHERE id=%s AND tenant_id=%s
            """, (message_id, user[5]))
            message = cursor.fetchone()
            if not message:
                return jsonify({"success": False, "message": "Message not found."}), 404
            if scope == "everyone" and message[0] != user[0]:
                return jsonify({"success": False, "message": "Only the sender can delete a message for everyone."}), 403
            if scope == "everyone":
                cursor.execute("""
                    UPDATE office_messages SET deleted_for_everyone=TRUE, updated_at=NOW()
                    WHERE id=%s AND tenant_id=%s
                """, (message_id, user[5]))
            else:
                cursor.execute("""
                    INSERT INTO office_message_deletions
                        (message_id, user_id, tenant_id)
                    VALUES (%s, %s, %s)
                    ON CONFLICT DO NOTHING
                """, (message_id, user[0], user[5]))
            conversation_id = message[1]
    socketio.emit("office_message_deleted", {
        "id": message_id, "scope": scope, "conversation_id": conversation_id,
    }, room=f"office:{conversation_id}")
    return jsonify({"success": True, "scope": scope})


@app.route("/api/office/messages/<int:message_id>/reactions", methods=["POST", "DELETE"])
def office_message_reaction(message_id):
    user, error = require_active_workspace()
    if error:
        return error
    data = get_request_data()
    emoji = str(data.get("emoji") or "").strip()[:24]
    if not emoji:
        return jsonify({"success": False, "message": "Choose a reaction."}), 400
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT m.conversation_id
                FROM office_messages m
                JOIN office_conversation_participants p
                  ON p.conversation_id=m.conversation_id AND p.tenant_id=m.tenant_id
                 AND p.user_id=%s AND p.left_at IS NULL
                WHERE m.id=%s AND m.tenant_id=%s
            """, (user[0], message_id, user[5]))
            message = cursor.fetchone()
            if not message:
                return jsonify({"success": False, "message": "Message not found."}), 404
            if request.method == "POST":
                cursor.execute("""
                    INSERT INTO office_message_reactions
                        (message_id, tenant_id, user_id, emoji)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT DO NOTHING
                """, (message_id, user[5], user[0], emoji))
            else:
                cursor.execute("""
                    DELETE FROM office_message_reactions
                    WHERE message_id=%s AND tenant_id=%s AND user_id=%s AND emoji=%s
                """, (message_id, user[5], user[0], emoji))
            conversation_id = message[0]
    socketio.emit("office_reaction", {
        "message_id": message_id, "conversation_id": conversation_id,
        "emoji": emoji, "user_id": user[0],
        "action": "add" if request.method == "POST" else "remove",
    }, room=f"office:{conversation_id}")
    return jsonify({"success": True})


@app.route("/api/office/conversations/<int:conversation_id>/calls", methods=["POST"])
def office_create_call(conversation_id):
    user, error = require_active_workspace()
    if error:
        return error
    data = get_request_data()
    call_type = str(data.get("call_type") or "").lower()
    if call_type not in {"voice", "video"}:
        return jsonify({"success": False, "message": "Choose voice or video."}), 400
    call_id = uuid.uuid4()
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT 1 FROM office_conversation_participants
                WHERE conversation_id=%s AND tenant_id=%s AND user_id=%s AND left_at IS NULL
            """, (conversation_id, user[5], user[0]))
            if not cursor.fetchone():
                return jsonify({"success": False, "message": "Conversation not found."}), 404
            cursor.execute("""
                INSERT INTO office_call_sessions
                    (id, tenant_id, conversation_id, initiated_by, call_type)
                VALUES (%s, %s, %s, %s, %s)
            """, (call_id, user[5], conversation_id, user[0], call_type))
    socketio.emit("office_call_ringing", {
        "call_id": str(call_id),
        "conversation_id": conversation_id,
        "initiator_id": user[0],
        "initiator_name": user[1],
        "call_type": call_type,
    }, room=f"office:{conversation_id}")
    return jsonify({"success": True, "call": {
        "id": str(call_id), "conversation_id": conversation_id,
        "call_type": call_type, "status": "ringing",
    }}), 201


@app.route("/api/leave/draft", methods=["POST"])
def leave_request_draft():
    user, error = require_active_workspace()
    if error:
        return error
    data = get_request_data()
    leave_type = str(data.get("leave_type") or "personal").lower()
    start_date = str(data.get("start_date") or "")
    end_date = str(data.get("end_date") or "")
    reason = str(data.get("reason") or "").strip()
    if leave_type not in {"annual", "sick", "personal", "unpaid", "other"}:
        return jsonify({"success": False, "message": "Choose a valid leave type."}), 400
    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except ValueError:
        return jsonify({"success": False, "message": "Enter valid start and end dates."}), 400
    if end < start:
        return jsonify({"success": False, "message": "End date cannot be before start date."}), 400
    if not reason or len(reason) > 2000:
        return jsonify({"success": False, "message": "Explain the leave request in 1 to 2000 characters."}), 400
    draft = (
        f"Subject: Leave Request - {start.isoformat()} to {end.isoformat()}\n\n"
        f"Dear {user[6] or 'Manager'},\n\n"
        f"I would like to request {leave_type} leave from {start.isoformat()} "
        f"to {end.isoformat()}.\n\nReason: {reason}\n\n"
        f"Kind regards,\n{user[1]}"
    )
    return jsonify({"success": True, "draft": draft})


@app.route("/api/leave/requests", methods=["GET", "POST"])
def leave_requests():
    user, error = require_active_workspace()
    if error:
        return error
    if request.method == "POST":
        data = get_request_data()
        leave_type = str(data.get("leave_type") or "").lower()
        reason = str(data.get("reason") or "").strip()
        ai_draft = str(data.get("ai_draft") or "").strip()[:10000]
        try:
            start = date.fromisoformat(str(data.get("start_date") or ""))
            end = date.fromisoformat(str(data.get("end_date") or ""))
        except ValueError:
            return jsonify({"success": False, "message": "Enter valid leave dates."}), 400
        if leave_type not in {"annual", "sick", "personal", "unpaid", "other"}:
            return jsonify({"success": False, "message": "Choose a valid leave type."}), 400
        if end < start or not reason or len(reason) > 2000:
            return jsonify({"success": False, "message": "Provide valid dates and a leave reason."}), 400
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    INSERT INTO leave_requests
                        (tenant_id, employee_user_id, leave_type, start_date, end_date, reason, ai_draft)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                """, (user[5], user[0], leave_type, start, end, reason, ai_draft or None))
                leave_id = cursor.fetchone()[0]
                cursor.execute("""
                    SELECT id, full_name, email FROM users
                    WHERE tenant_id=%s AND role='tenant_admin' AND account_status='active'
                    ORDER BY id ASC
                """, (user[5],))
                admins = cursor.fetchall()
                for admin in admins:
                    cursor.execute("""
                        INSERT INTO notifications
                            (tenant_id, user_id, title, message, category)
                        VALUES (%s, %s, 'Leave request submitted',
                                %s, 'leave')
                    """, (user[5], admin[0],
                          f"{user[1]} requested {leave_type} leave from {start.isoformat()} to {end.isoformat()}.",
                         ))
                    try:
                        admin_user = (admin[0], admin[1], admin[2], "tenant_admin", "active", user[5])
                        sender, access_token = gmail_credentials_for_user(admin_user)
                        message = EmailMessage()
                        message["To"] = admin[2]
                        message["From"] = sender
                        message["Subject"] = f"Leave request: {user[1]} - {start.isoformat()} to {end.isoformat()}"
                        message.set_content(
                            f"{user[1]} has submitted a {leave_type} leave request.\n"
                            f"Dates: {start.isoformat()} to {end.isoformat()}\n"
                            f"Reason: {reason}\n\n"
                            "Please review this request in AI Business OS."
                        )
                        encoded = base64.urlsafe_b64encode(
                            message.as_bytes(policy=policy.SMTP)
                        ).decode().rstrip("=")
                        gmail_api_request(access_token, "messages/send", {"raw": encoded})
                        cursor.execute("""
                            INSERT INTO audit_logs
                                (tenant_id, actor_user_id, actor_role, action, resource_type, resource_id, description)
                            VALUES (%s, %s, %s, 'leave.ceo_email_sent', 'leave_request', %s, %s)
                        """, (user[5], user[0], user[3], str(leave_id), f"Leave notification emailed to {admin[2]}"))
                    except Exception as exc:
                        app.logger.info("Leave request notification email unavailable for CEO %s: %s", admin[0], exc)
                cursor.execute("""
                    INSERT INTO audit_logs
                        (tenant_id, actor_user_id, actor_role, action, resource_type, resource_id, description)
                    VALUES (%s, %s, %s, 'leave.request_submitted', 'leave_request', %s, %s)
                """, (user[5], user[0], user[3], str(leave_id), f"{leave_type} leave request"))
        socketio.emit("leave_request_created", {
            "tenant_id": user[5], "leave_id": leave_id,
        }, room=f"tenant:{user[5]}")
        return jsonify({"success": True, "leave_request_id": leave_id}), 201

    with get_connection() as connection:
        with connection.cursor() as cursor:
            if user[3] == "tenant_admin":
                cursor.execute("""
                    SELECT l.id, l.employee_user_id, u.full_name, l.leave_type,
                           l.start_date, l.end_date, l.reason, l.ai_draft, l.status,
                           l.decision_reason, l.decided_at, l.created_at
                    FROM leave_requests l JOIN users u ON u.id=l.employee_user_id
                    WHERE l.tenant_id=%s
                    ORDER BY l.created_at DESC LIMIT 500
                """, (user[5],))
            elif user[3] == "employee":
                cursor.execute("""
                    SELECT l.id, l.employee_user_id, u.full_name, l.leave_type,
                           l.start_date, l.end_date, l.reason, l.ai_draft, l.status,
                           l.decision_reason, l.decided_at, l.created_at
                    FROM leave_requests l JOIN users u ON u.id=l.employee_user_id
                    WHERE l.tenant_id=%s AND l.employee_user_id=%s
                    ORDER BY l.created_at DESC LIMIT 500
                """, (user[5], user[0]))
            else:
                return jsonify({"success": False, "message": "Leave requests require a company workspace."}), 403
            rows = cursor.fetchall()
    return jsonify({"success": True, "leave_requests": [{
        "id": row[0], "employee_user_id": row[1], "employee_name": row[2],
        "leave_type": row[3], "start_date": row[4].isoformat(),
        "end_date": row[5].isoformat(), "reason": row[6], "ai_draft": row[7],
        "status": row[8], "decision_reason": row[9],
        "decided_at": row[10].isoformat() if row[10] else None,
        "created_at": row[11].isoformat(),
    } for row in rows]})


@app.route("/api/leave/requests/<int:leave_id>/cancel", methods=["POST"])
def cancel_leave_request(leave_id):
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] != "employee":
        return jsonify({"success": False, "message": "Only employees may cancel their own leave requests."}), 403
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                UPDATE leave_requests
                SET status='cancelled', updated_at=NOW()
                WHERE id=%s AND tenant_id=%s AND employee_user_id=%s AND status='pending'
                RETURNING id
            """, (leave_id, user[5], user[0]))
            cancelled = cursor.fetchone()
            if not cancelled:
                return jsonify({"success": False, "message": "Pending leave request not found."}), 409
            cursor.execute("""
                INSERT INTO audit_logs
                    (tenant_id, actor_user_id, actor_role, action, resource_type, resource_id, description)
                VALUES (%s, %s, %s, 'leave.request_cancelled', 'leave_request', %s, 'Employee cancelled pending leave request')
            """, (user[5], user[0], user[3], str(leave_id)))
    return jsonify({"success": True, "status": "cancelled"})


@app.route("/api/leave/requests/<int:leave_id>/decision", methods=["POST"])
def decide_leave_request(leave_id):
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] != "tenant_admin":
        return jsonify({"success": False, "message": "Only tenant administrators may decide leave requests."}), 403
    data = get_request_data()
    decision = str(data.get("decision") or "").lower()
    reason = str(data.get("reason") or "").strip()[:2000]
    if decision not in {"approved", "rejected"}:
        return jsonify({"success": False, "message": "Decision must be approved or rejected."}), 400
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                UPDATE leave_requests
                SET status=%s, decision_reason=%s, decided_by=%s, decided_at=NOW(), updated_at=NOW()
                WHERE id=%s AND tenant_id=%s AND status='pending'
                RETURNING employee_user_id
            """, (decision, reason or None, user[0], leave_id, user[5]))
            employee = cursor.fetchone()
            if not employee:
                return jsonify({"success": False, "message": "Leave request not found or already decided."}), 409
            cursor.execute("""
                INSERT INTO notifications
                    (tenant_id, user_id, title, message, category)
                VALUES (%s, %s, %s, %s, 'leave')
            """, (user[5], employee[0],
                  "Leave request approved" if decision == "approved" else "Leave request rejected",
                  reason or f"Your leave request was {decision}."))
    return jsonify({"success": True, "status": decision})


EMPLOYEE_POSITIONS = {
    "Manager", "HR", "Team Leader", "Developer", "Designer",
    "Marketing", "Sales", "Accountant", "Employee", "Other",
}
EMPLOYMENT_TYPES = {"full_time", "part_time", "contract", "intern"}


@app.route("/api/employees", methods=["GET"])
def list_employees():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] != "tenant_admin":
        return jsonify({"success": False, "message": "CEO permission required."}), 403

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT e.id, e.user_id, e.employee_code, e.full_name, e.email, e.phone, e.position,
                       e.department, e.employment_type, e.joining_date, e.status, e.created_at,
                       COALESCE((SELECT p.can_create FROM user_feature_permissions p
                           JOIN platform_features f ON f.id = p.feature_id
                           WHERE p.user_id = e.user_id AND p.tenant_id = e.tenant_id
                             AND f.feature_key = 'gmail'), FALSE) AS gmail_can_send,
                       COALESCE(p.can_create_content, TRUE) AS can_create_content,
                       COALESCE(p.can_edit_drafts, TRUE) AS can_edit_drafts,
                       COALESCE(p.can_publish, TRUE) AS can_publish,
                       COALESCE(p.require_approval, FALSE) AS require_approval,
                       COALESCE(p.can_approve_content, FALSE) AS can_approve_content,
                       COALESCE(p.assigned_social_accounts, '[]'::jsonb) AS assigned_social_accounts,
                       u.last_login_at,
                       u.account_status
                FROM employees e
                LEFT JOIN employee_content_permissions p ON p.employee_id = e.id
                LEFT JOIN users u ON u.id=e.user_id
                WHERE e.tenant_id = %s
                ORDER BY CASE WHEN e.status = 'active' THEN 0 ELSE 1 END, e.full_name
            """, (user[5],))
            rows = cursor.fetchall()

    records = [{
        "id": row[0], "user_id": row[1], "employee_code": row[2], "full_name": row[3],
        "email": row[4], "phone": row[5], "position": row[6],
        "department": row[7], "employment_type": row[8],
        "joining_date": row[9].isoformat() if row[9] else None,
        "status": row[10], "created_at": row[11].isoformat() if row[11] else None,
        "gmail_can_send": row[12],
        "can_create_content": row[13], "can_edit_drafts": row[14],
        "can_publish": row[15], "require_approval": row[16],
        "can_approve_content": row[17],
        "assigned_social_accounts": row[18] or [],
        "last_login_at": row[19].isoformat() if row[19] else None,
        "login_account_status": row[20] or "inactive",
    } for row in rows]
    return jsonify({
        "success": True,
        "employees": records,
        "summary": {
            "total": len(records),
            "active": sum(item["status"] == "active" for item in records),
            "inactive": sum(item["status"] == "inactive" for item in records),
        },
    })


@app.route("/api/employees", methods=["POST"])
def create_employee():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] != "tenant_admin":
        return jsonify({"success": False, "message": "CEO permission required."}), 403

    data = get_request_data()
    name = str(data.get("full_name") or "").strip()
    email = str(data.get("email") or "").strip().lower()
    position = str(data.get("position") or "").strip()
    department = str(data.get("department") or "").strip()
    employment_type = str(data.get("employment_type") or "full_time").strip()
    employee_code = None
    phone = str(data.get("phone") or "").strip() or None
    joining_date = str(data.get("joining_date") or "").strip() or None
    create_login_account = data.get("create_login_account", False)
    if not isinstance(create_login_account, bool):
        return jsonify({"success": False, "message": "Choose whether to create an employee login."}), 400
    password = data.get("password", "")
    confirm_password = data.get("confirm_password", "")
    if create_login_account:
        if not isinstance(password, str) or not isinstance(confirm_password, str):
            return jsonify({"success": False, "message": "Enter a valid initial password."}), 400
        if password != confirm_password:
            return jsonify({"success": False, "message": "The initial passwords do not match."}), 400
        if len(password) < 8:
            return jsonify({"success": False, "message": "Password must contain at least 8 characters."}), 400
    else:
        password = ""

    if not name or len(name) > 150:
        return jsonify({"success": False, "message": "Enter a name up to 150 characters."}), 400
    if not valid_email(email):
        return jsonify({"success": False, "message": "Enter a valid email address."}), 400
    if position not in EMPLOYEE_POSITIONS:
        return jsonify({"success": False, "message": "Select a valid employee position."}), 400
    if not department or len(department) > 100:
        return jsonify({"success": False, "message": "Enter a department up to 100 characters."}), 400
    if employment_type not in EMPLOYMENT_TYPES:
        return jsonify({"success": False, "message": "Select a valid employment type."}), 400
    if phone and not re.fullmatch(r"[+()0-9 .-]{7,40}", phone):
        return jsonify({"success": False, "message": "Enter a valid phone number."}), 400
    if employee_code and len(employee_code) > 50:
        return jsonify({"success": False, "message": "Employee ID must be 50 characters or fewer."}), 400
    if joining_date:
        try:
            datetime.strptime(joining_date, "%Y-%m-%d")
        except ValueError:
            return jsonify({"success": False, "message": "Enter a valid joining date."}), 400
    password_hash = generate_password_hash(password) if create_login_account else None

    try:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT 1 FROM employees
                    WHERE tenant_id = %s AND LOWER(email) = %s
                    LIMIT 1
                """, (user[5], email))
                if cursor.fetchone():
                    return jsonify({"success": False, "message": "An employee with this email already exists."}), 409
                cursor.execute("""
                    SELECT id, tenant_id, role, account_status
                    FROM users WHERE LOWER(email) = %s
                    FOR UPDATE
                """, (email,))
                account = cursor.fetchone()
                if account and (account[1] != user[5] or account[2] != "employee"):
                    return jsonify({"success": False, "message": "This email is already assigned to another account."}), 409
                if account and account[3] != "active":
                    if create_login_account:
                        cursor.execute("""
                            UPDATE users SET account_status='active', updated_at=NOW()
                            WHERE id=%s AND tenant_id=%s AND role='employee'
                        """, (account[0], user[5]))
                        cursor.execute("SELECT account_status FROM users WHERE id=%s", (account[0],))
                        if not cursor.fetchone():
                            return jsonify({"success": False, "message": "The employee account could not be activated."}), 409
                    else:
                        return jsonify({"success": False, "message": "The employee account must be active before it can be linked to the directory."}), 409

                employee_user_id = account[0] if account else None
                if create_login_account:
                    if account:
                        cursor.execute("""
                            UPDATE users
                            SET password_hash=%s, account_status='active',
                                approved_by=%s, approved_at=COALESCE(approved_at, NOW()),
                                updated_at=NOW()
                            WHERE id=%s AND tenant_id=%s AND role='employee'
                        """, (password_hash, user[0], account[0], user[5]))
                    else:
                        cursor.execute("""
                            INSERT INTO users
                                (full_name, email, password_hash, role, account_status,
                                 tenant_id, approved_by, approved_at)
                            VALUES (%s, %s, %s, 'employee', 'active', %s, %s, NOW())
                            RETURNING id
                        """, (name, email, password_hash, user[5], user[0]))
                        employee_user_id = cursor.fetchone()[0]

                cursor.execute("""
                    INSERT INTO employees
                        (tenant_id, user_id, employee_code, full_name, email, phone,
                         position, department, employment_type, joining_date)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                """, (
                    user[5], employee_user_id, employee_code,
                    name, email, phone, position, department, employment_type,
                    joining_date,
                ))
                employee_id = cursor.fetchone()[0]
                employee_code = f"{101 + employee_id - 1}"
                cursor.execute("""
                    UPDATE employees SET employee_code=%s, updated_at=NOW()
                    WHERE id=%s AND tenant_id=%s
                """, (employee_code, employee_id, user[5]))
                cursor.execute("""
                    INSERT INTO employee_content_permissions
                        (employee_id, tenant_id, can_create_content, can_edit_drafts,
                         can_publish, require_approval, can_approve_content,
                         assigned_social_accounts)
                    VALUES (%s, %s, TRUE, TRUE, TRUE, FALSE, FALSE, '[]'::jsonb)
                    ON CONFLICT (employee_id) DO NOTHING
                """, (employee_id, user[5]))
                cursor.execute("""
                    INSERT INTO audit_logs
                        (tenant_id, actor_user_id, actor_role, action,
                         resource_type, resource_id, description)
                    VALUES (%s, %s, %s, 'employee.created', 'employee', %s, %s)
                """, (user[5], user[0], user[3], str(employee_id), f"Added employee {name}"))
        return jsonify({
            "success": True,
            "employee_id": employee_id,
            "employee_code": employee_code,
            "account_created": create_login_account,
            "login_id": email if create_login_account else None,
            "message": "Employee and login account created." if create_login_account else "Employee record saved.",
        }), 201
    except UniqueViolation:
        return jsonify({
            "success": False,
            "message": "An employee or login account already uses this email or employee ID.",
        }), 409
    except Exception:
        app.logger.exception("Employee creation failed")
        return jsonify({"success": False, "message": "Unable to save employee. Check for a duplicate email or employee ID."}), 500


@app.route("/api/employees/<int:employee_id>", methods=["PATCH"])
def update_employee(employee_id):
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] != "tenant_admin":
        return jsonify({"success": False, "message": "CEO permission required."}), 403

    data = get_request_data()
    status = data.get("status")
    with get_connection() as connection:
        with connection.cursor() as cursor:
            if status is not None:
                if status not in ("active", "inactive"):
                    return jsonify({"success": False, "message": "Invalid employee status."}), 400
                cursor.execute("""
                    UPDATE employees SET status = %s, updated_at = NOW()
                    WHERE id = %s AND tenant_id = %s
                    RETURNING id, user_id, full_name
                """, (status, employee_id, user[5]))
                employee = cursor.fetchone()
                if not employee:
                    return jsonify({"success": False, "message": "Employee not found."}), 404
                if employee[1]:
                    cursor.execute("""
                    UPDATE users SET account_status = %s,
                        session_version = session_version + 1, updated_at = NOW()
                        WHERE id = %s AND role = 'employee' AND tenant_id = %s
                    """, ("active" if status == "active" else "suspended", employee[1], user[5]))
                action = f"employee.{status}"
                description = f"Set {employee[2]} to {status}"
            else:
                name = str(data.get("full_name") or "").strip()
                email = str(data.get("email") or "").strip().lower()
                position = str(data.get("position") or "").strip()
                department = str(data.get("department") or "").strip()
                employment_type = str(data.get("employment_type") or "full_time").strip()
                phone = str(data.get("phone") or "").strip() or None
                employee_code = str(data.get("employee_code") or "").strip() or None
                joining_date = str(data.get("joining_date") or "").strip() or None
                if not name or len(name) > 150 or not valid_email(email):
                    return jsonify({"success": False, "message": "Enter a valid name and email."}), 400
                if position not in EMPLOYEE_POSITIONS or not department or len(department) > 100:
                    return jsonify({"success": False, "message": "Choose a valid position and department."}), 400
                if employment_type not in EMPLOYMENT_TYPES:
                    return jsonify({"success": False, "message": "Select a valid employment type."}), 400
                if phone and not re.fullmatch(r"[+()0-9 .-]{7,40}", phone):
                    return jsonify({"success": False, "message": "Enter a valid phone number."}), 400
                if joining_date:
                    try:
                        datetime.strptime(joining_date, "%Y-%m-%d")
                    except ValueError:
                        return jsonify({"success": False, "message": "Enter a valid joining date."}), 400
                cursor.execute("SELECT user_id FROM employees WHERE id = %s AND tenant_id = %s FOR UPDATE", (employee_id, user[5]))
                existing = cursor.fetchone()
                if not existing:
                    return jsonify({"success": False, "message": "Employee not found."}), 404
                linked_user_id = existing[0]
                if linked_user_id:
                    cursor.execute("SELECT 1 FROM users WHERE LOWER(email) = %s AND id <> %s", (email, linked_user_id))
                else:
                    cursor.execute("SELECT 1 FROM users WHERE LOWER(email) = %s", (email,))
                if cursor.fetchone():
                    return jsonify({"success": False, "message": "This email is already assigned to another account."}), 409
                cursor.execute("""
                    UPDATE employees SET full_name = %s, email = %s, phone = %s,
                        position = %s, department = %s, employment_type = %s,
                        employee_code = %s, joining_date = %s, updated_at = NOW()
                    WHERE id = %s AND tenant_id = %s
                """, (name, email, phone, position, department, employment_type,
                      employee_code, joining_date, employee_id, user[5]))
                if linked_user_id:
                    cursor.execute("""
                        UPDATE users SET full_name = %s, email = %s, updated_at = NOW()
                        WHERE id = %s AND tenant_id = %s AND role = 'employee'
                    """, (name, email, linked_user_id, user[5]))
                status = "updated"
                action = "employee.updated"
                description = f"Updated employee {name}"
            cursor.execute("""
                INSERT INTO audit_logs
                    (tenant_id, actor_user_id, actor_role, action,
                     resource_type, resource_id, description)
                VALUES (%s, %s, %s, %s, 'employee', %s, %s)
            """, (user[5], user[0], user[3], action, str(employee_id), description))
    return jsonify({"success": True, "message": f"Employee {status}."})


@app.route("/api/employees/<int:employee_id>/permissions/email", methods=["PATCH"])
def update_employee_email_permission(employee_id):
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] != "tenant_admin":
        return jsonify({"success": False, "message": "Only the company administrator can change employee permissions."}), 403
    can_send = get_request_data().get("can_send")
    if not isinstance(can_send, bool):
        return jsonify({"success": False, "message": "can_send must be true or false."}), 400
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""SELECT e.user_id, e.full_name, e.status, u.account_status
                FROM employees e LEFT JOIN users u ON u.id=e.user_id AND u.tenant_id=e.tenant_id
                WHERE e.id=%s AND e.tenant_id=%s FOR UPDATE OF e""", (employee_id, user[5]))
            employee = cursor.fetchone()
            if not employee:
                return jsonify({"success": False, "message": "Employee not found."}), 404
            if not employee[0]:
                return jsonify({"success": False, "message": "This employee needs an active company login before permissions can be assigned."}), 409
            if employee[2] != "active" or employee[3] != "active":
                return jsonify({"success": False, "message": "Permissions can only be assigned to active employee accounts."}), 409
            cursor.execute("SELECT id FROM platform_features WHERE feature_key='gmail'")
            feature = cursor.fetchone()
            if not feature:
                return jsonify({"success": False, "message": "Email permissions are not initialized. Apply the database update and retry."}), 503
            cursor.execute("""INSERT INTO user_feature_permissions
                (user_id, tenant_id, feature_id, can_view, can_create, can_edit, can_delete, can_approve, updated_by)
                VALUES (%s,%s,%s,FALSE,%s,FALSE,FALSE,FALSE,%s)
                ON CONFLICT (user_id, tenant_id, feature_id) DO UPDATE SET
                    can_create=EXCLUDED.can_create, updated_by=EXCLUDED.updated_by, updated_at=NOW()""",
                (employee[0], user[5], feature[0], can_send, user[0]))
            cursor.execute("""INSERT INTO audit_logs
                (tenant_id, actor_user_id, actor_role, action, resource_type, resource_id, description)
                VALUES (%s,%s,%s,'employee.permission_changed','employee',%s,%s)""",
                (user[5], user[0], user[3], str(employee_id), f"Email send permission {'granted to' if can_send else 'revoked from'} {employee[1]}"))
    return jsonify({"success": True, "can_send": can_send})


@app.route("/api/employees/<int:employee_id>/permissions/content", methods=["PATCH"])
def update_employee_content_permissions(employee_id):
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] != "tenant_admin":
        return jsonify({
            "success": False,
            "message": "Only the company administrator can change content permissions.",
        }), 403

    data = get_request_data()
    boolean_fields = (
        "can_create_content", "can_edit_drafts", "can_publish",
        "require_approval", "can_approve_content",
    )
    assigned = data.get("assigned_social_accounts")

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT e.id, e.status, e.user_id,
                       p.can_create_content, p.can_edit_drafts, p.can_publish,
                       p.require_approval, p.can_approve_content,
                       p.assigned_social_accounts
                FROM employees e
                LEFT JOIN employee_content_permissions p ON p.employee_id = e.id
                WHERE e.id=%s AND e.tenant_id=%s
                FOR UPDATE OF e
            """, (employee_id, user[5]))
            employee = cursor.fetchone()
            if not employee:
                return jsonify({"success": False, "message": "Employee not found."}), 404
            if employee[1] != "active" or not employee[2]:
                return jsonify({
                    "success": False,
                    "message": "Content permissions can only be assigned to active employee accounts.",
                }), 409

            existing = None
            if employee[3] is not None:
                existing = employee[3:9]

            merged = {
                "can_create_content": data.get("can_create_content", existing[0] if existing else True),
                "can_edit_drafts": data.get("can_edit_drafts", existing[1] if existing else True),
                "can_publish": data.get("can_publish", existing[2] if existing else True),
                "require_approval": data.get("require_approval", existing[3] if existing else False),
                "can_approve_content": data.get("can_approve_content", existing[4] if existing else False),
            }
            for key, value in merged.items():
                if not isinstance(value, bool):
                    return jsonify({"success": False, "message": f"{key} must be true or false."}), 400

            if assigned is not None:
                if not isinstance(assigned, list):
                    return jsonify({
                        "success": False,
                        "message": "assigned_social_accounts must be an array.",
                    }), 400
                validated_assignments = []
                for item in assigned:
                    if isinstance(item, str):
                        platform = item.strip().lower()
                        if platform not in CONTENT_PLATFORMS:
                            return jsonify({
                                "success": False,
                                "message": f"Unsupported social platform: {item}",
                            }), 400
                        validated_assignments.append(platform)
                    elif isinstance(item, dict):
                        platform = str(item.get("platform") or "").strip().lower()
                        account_id = str(item.get("account_id") or "").strip()
                        if platform not in CONTENT_PLATFORMS:
                            return jsonify({
                                "success": False,
                                "message": f"Unsupported social platform: {platform}",
                            }), 400
                        entry = {"platform": platform}
                        if account_id:
                            provider = "meta" if platform == "facebook" else platform
                            cursor.execute("""
                                SELECT 1 FROM provider_connections
                                WHERE tenant_id=%s AND provider=%s
                                  AND external_account_id=%s
                            """, (user[5], provider, account_id))
                            if not cursor.fetchone():
                                return jsonify({
                                    "success": False,
                                    "message": "The assigned social account does not belong to this company.",
                                }), 400
                            entry["account_id"] = account_id
                        validated_assignments.append(entry)
                    else:
                        return jsonify({
                            "success": False,
                            "message": "Each assignment must be a platform name or an object.",
                        }), 400
                merged["assigned_social_accounts"] = validated_assignments
            else:
                merged["assigned_social_accounts"] = (
                    existing[5] if existing and existing[5] is not None else []
                )

            cursor.execute("""
                INSERT INTO employee_content_permissions
                    (employee_id, tenant_id, can_create_content, can_edit_drafts,
                     can_publish, require_approval, can_approve_content,
                     assigned_social_accounts, updated_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                ON CONFLICT (employee_id) DO UPDATE SET
                    can_create_content=EXCLUDED.can_create_content,
                    can_edit_drafts=EXCLUDED.can_edit_drafts,
                    can_publish=EXCLUDED.can_publish,
                    require_approval=EXCLUDED.require_approval,
                    can_approve_content=EXCLUDED.can_approve_content,
                    assigned_social_accounts=EXCLUDED.assigned_social_accounts,
                    updated_by=EXCLUDED.updated_by,
                    updated_at=NOW()
            """, (
                employee_id, user[5],
                merged["can_create_content"], merged["can_edit_drafts"],
                merged["can_publish"], merged["require_approval"],
                merged["can_approve_content"],
                json.dumps(merged["assigned_social_accounts"]), user[0],
            ))
            cursor.execute("""
                INSERT INTO audit_logs
                    (tenant_id, actor_user_id, actor_role, action,
                     resource_type, resource_id, description)
                VALUES (%s, %s, %s, 'employee.content_permissions_changed',
                        'employee', %s, %s)
            """, (
                user[5], user[0], user[3], str(employee_id),
                "Updated content permissions and social account assignments.",
            ))

    return jsonify({"success": True, "employee_id": employee_id, **merged})


@app.route("/api/campaigns", methods=["GET", "POST"])
def campaigns_api():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] != "tenant_admin":
        return jsonify({"success": False, "message": "CEO permission required."}), 403

    if request.method == "GET":
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT id, name, objective, start_date, end_date,
                           CASE WHEN status = 'cancelled' THEN status
                                WHEN end_date < CURRENT_DATE THEN 'completed'
                                WHEN start_date <= CURRENT_DATE THEN 'active'
                                ELSE 'planned' END AS display_status,
                           created_at
                    FROM campaigns WHERE tenant_id = %s
                    ORDER BY start_date DESC, created_at DESC
                """, (user[5],))
                rows = cursor.fetchall()
        campaigns = [{"id": row[0], "name": row[1], "objective": row[2],
                      "start_date": row[3].isoformat(), "end_date": row[4].isoformat(),
                      "status": row[5], "created_at": row[6].isoformat()} for row in rows]
        return jsonify({"success": True, "campaigns": campaigns, "summary": {
            "total": len(campaigns),
            "active": sum(c["status"] == "active" for c in campaigns),
            "completed": sum(c["status"] == "completed" for c in campaigns),
        }})

    data = get_request_data()
    name = str(data.get("name") or "").strip()
    objective = str(data.get("objective") or "").strip()
    start_date = str(data.get("start_date") or "").strip()
    end_date = str(data.get("end_date") or "").strip()
    if not name or len(name) > 200 or not objective or len(objective) > 3000:
        return jsonify({"success": False, "message": "Enter a campaign name and objective within the allowed length."}), 400
    try:
        start = datetime.strptime(start_date, "%Y-%m-%d").date()
        end = datetime.strptime(end_date, "%Y-%m-%d").date()
    except ValueError:
        return jsonify({"success": False, "message": "Select valid campaign dates."}), 400
    if end < start:
        return jsonify({"success": False, "message": "End date must be on or after the start date."}), 400
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                INSERT INTO campaigns (tenant_id, created_by, name, objective, start_date, end_date)
                VALUES (%s, %s, %s, %s, %s, %s) RETURNING id
            """, (user[5], user[0], name, objective, start, end))
            campaign_id = cursor.fetchone()[0]
            cursor.execute("""
                INSERT INTO audit_logs (tenant_id, actor_user_id, actor_role, action, resource_type, resource_id, description)
                VALUES (%s, %s, %s, 'campaign.created', 'campaign', %s, %s)
            """, (user[5], user[0], user[3], str(campaign_id), f"Created campaign {name}"))
    return jsonify({"success": True, "campaign_id": campaign_id, "message": "Campaign saved."}), 201


@app.route("/api/tasks", methods=["GET", "POST"])
def tasks_api():
    user, error = require_active_workspace()
    if error:
        return error
    tenant_id = user[5]
    if request.method == "GET":
        with get_connection() as connection:
            with connection.cursor() as cursor:
                if user[3] == "tenant_admin":
                    cursor.execute("""
                        SELECT task.id, task.title, task.description, task.due_date,
                               task.status, task.assigned_to, u.full_name
                        FROM employee_tasks task JOIN users u ON u.id = task.assigned_to
                        WHERE task.tenant_id = %s
                        ORDER BY CASE WHEN task.status = 'completed' THEN 1 ELSE 0 END,
                                 task.due_date NULLS LAST, task.created_at DESC
                    """, (tenant_id,))
                elif user[3] == "employee":
                    cursor.execute("""
                        SELECT task.id, task.title, task.description, task.due_date,
                               task.status, task.assigned_to, u.full_name
                        FROM employee_tasks task JOIN users u ON u.id = task.assigned_to
                        WHERE task.tenant_id = %s AND task.assigned_to = %s
                        ORDER BY CASE WHEN task.status = 'completed' THEN 1 ELSE 0 END,
                                 task.due_date NULLS LAST, task.created_at DESC
                    """, (tenant_id, user[0]))
                else:
                    return jsonify({"success": False, "message": "Tasks require a business workspace."}), 403
                rows = cursor.fetchall()
        tasks = [{"id": row[0], "title": row[1], "description": row[2],
                  "due_date": row[3].isoformat() if row[3] else None,
                  "status": row[4], "assigned_to": row[5], "assignee": row[6]} for row in rows]
        return jsonify({"success": True, "tasks": tasks, "summary": {
            "total": len(tasks), "in_progress": sum(task["status"] == "in_progress" for task in tasks),
            "completed": sum(task["status"] == "completed" for task in tasks),
        }})

    if user[3] != "tenant_admin":
        return jsonify({"success": False, "message": "CEO permission required to assign tasks."}), 403
    data = get_request_data()
    title = str(data.get("title") or "").strip()
    description = str(data.get("description") or "").strip()
    assignee_id = data.get("assigned_to")
    due_date = str(data.get("due_date") or "").strip() or None
    if not title or len(title) > 200 or len(description) > 4000:
        return jsonify({"success": False, "message": "Enter a task title and description within the allowed length."}), 400
    if not isinstance(assignee_id, int) or assignee_id <= 0:
        return jsonify({"success": False, "message": "Choose an active employee account."}), 400
    if due_date:
        try: datetime.strptime(due_date, "%Y-%m-%d")
        except ValueError: return jsonify({"success": False, "message": "Select a valid due date."}), 400
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT u.id FROM users u JOIN employees e ON e.user_id = u.id
                WHERE u.id = %s AND u.tenant_id = %s AND u.role = 'employee'
                  AND u.account_status = 'active' AND e.status = 'active'
            """, (assignee_id, tenant_id))
            if not cursor.fetchone():
                return jsonify({"success": False, "message": "Employee account is not active or is outside this workspace."}), 404
            cursor.execute("""
                INSERT INTO employee_tasks (tenant_id, assigned_to, created_by, title, description, due_date)
                VALUES (%s, %s, %s, %s, %s, %s) RETURNING id
            """, (tenant_id, assignee_id, user[0], title, description, due_date))
            task_id = cursor.fetchone()[0]
            cursor.execute("""
                INSERT INTO audit_logs (tenant_id, actor_user_id, actor_role, action, resource_type, resource_id, description)
                VALUES (%s, %s, %s, 'task.assigned', 'task', %s, %s)
            """, (tenant_id, user[0], user[3], str(task_id), f"Assigned task {title}"))
            cursor.execute("""
                INSERT INTO notifications (tenant_id, user_id, title, message, category)
                VALUES (%s, %s, 'New task assigned', %s, 'task')
            """, (tenant_id, assignee_id, title))
    return jsonify({"success": True, "task_id": task_id, "message": "Task assigned."}), 201


@app.route("/api/tasks/<int:task_id>", methods=["PATCH"])
def update_task(task_id):
    user, error = require_active_workspace()
    if error:
        return error
    status = get_request_data().get("status")
    if status not in {"todo", "in_progress", "completed", "cancelled"}:
        return jsonify({"success": False, "message": "Choose a valid task status."}), 400
    with get_connection() as connection:
        with connection.cursor() as cursor:
            if user[3] == "tenant_admin":
                allowed = {"todo", "in_progress", "completed", "cancelled"}
                if status not in allowed: return jsonify({"success": False, "message": "Invalid status."}), 400
                cursor.execute("""
                    UPDATE employee_tasks SET status = %s, updated_at = NOW()
                    WHERE id = %s AND tenant_id = %s RETURNING id
                """, (status, task_id, user[5]))
            elif user[3] == "employee" and status in {"in_progress", "completed"}:
                cursor.execute("""
                    UPDATE employee_tasks SET status = %s, updated_at = NOW()
                    WHERE id = %s AND tenant_id = %s AND assigned_to = %s RETURNING id
                """, (status, task_id, user[5], user[0]))
            else:
                return jsonify({"success": False, "message": "You cannot set this task status."}), 403
            if not cursor.fetchone():
                return jsonify({"success": False, "message": "Task not found."}), 404
            cursor.execute("""
                INSERT INTO audit_logs (tenant_id, actor_user_id, actor_role, action, resource_type, resource_id, description)
                VALUES (%s, %s, %s, 'task.status_changed', 'task', %s, %s)
            """, (user[5], user[0], user[3], str(task_id), f"Set task to {status}"))
    return jsonify({"success": True, "message": f"Task marked {status}.", "status": status})


# ==================================================
# 11. AI ASSISTANT API
# ML CLASSIFIER + LOCAL QWEN
# ==================================================

@app.route("/api/ai/predict-intent", methods=["POST"])
def predict_intent_api():

    # AUTHENTICATION
    user = get_authenticated_user()

    if not user:
        return jsonify({
            "success": False,
            "message": "Please log in first."
        }), 401

    if user[4] != "active":
        return jsonify({
            "success": False,
            "message": "Your account is not active."
        }), 403

    if user[3] != "super_admin":
        if user[5] is None or user[8] != "active":
            return jsonify({
                "success": False,
                "message": "Your company workspace is not active."
            }), 403

    # INPUT VALIDATION
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "message": "Invalid JSON request."
        }), 400

    command = data.get("command")

    if not isinstance(command, str) or not command.strip():
        return jsonify({
            "success": False,
            "message": "Please provide a valid command."
        }), 400

    command = command.strip()

    if len(command) > 1000:
        return jsonify({
            "success": False,
            "message": "Command must be 1000 characters or fewer."
        }), 400

    conversation_id = data.get("conversation_id")
    if conversation_id is not None:
        if not isinstance(conversation_id, int) or conversation_id <= 0:
            return jsonify({
                "success": False,
                "message": "Invalid conversation identifier."
            }), 400

    try:
        # FIRST: OUR TRAINED ML MODEL CLASSIFIES THE REQUEST
        intent, confidence = classify_command(command)
        intent, routing_method = route_workflow_intent(command, intent)

        # SECOND: GET COMPANY INFORMATION
        business_name = user[7] or user[6] or ""

        with get_connection() as connection:
            with connection.cursor() as cursor:
                if conversation_id is None:
                    cursor.execute("""
                        INSERT INTO conversations (tenant_id, user_id, title)
                        VALUES (%s, %s, %s)
                        RETURNING id
                    """, (
                        user[5],
                        user[0],
                        command[:120]
                    ))
                    conversation_id = cursor.fetchone()[0]
                else:
                    cursor.execute("""
                        SELECT id
                        FROM conversations
                        WHERE id = %s AND user_id = %s
                          AND (tenant_id = %s OR tenant_id IS NULL)
                    """, (conversation_id, user[0], user[5]))
                    if not cursor.fetchone():
                        return jsonify({
                            "success": False,
                            "message": "Conversation not found."
                        }), 404

        # A useful, fully local starter plan for this common goal remains
        # available when the optional Qwen generation service is offline.
        normalized_command = command.lower()
        is_facebook_growth_request = (
            any(term in normalized_command for term in ("grow", "growth", "increase", "more", "views", "reach"))
            and any(term in normalized_command for term in ("facebook", "fb"))
        )

        action_result = None
        pending_tool = None

        # THIRD: LOCAL QWEN GENERATES THE RESPONSE OR A WORKFLOW TOOL SAVES IT
        if is_facebook_growth_request:
            assistant_response = (
                "## Facebook views growth plan (30 days)\n\n"
                "**Start with a baseline.** Record the last 28 days of reach, 3-second and 1-minute video views, watch time, shares, saves, comments, and follows. Compare rates as well as totals.\n\n"
                "**Weeks 1–2: build a repeatable cadence.** Publish 3–4 original posts each week: two short vertical videos, one practical carousel/photo post, and one question or customer story. Put the main benefit in the first 1–2 seconds, add readable captions, and make each post understandable without sound.\n\n"
                "**Weeks 3–4: test and repeat.** For each topic, test two different opening hooks while keeping the rest similar. Rework the strongest topic into a second format. Reply to real comments promptly and invite a specific response; avoid engagement bait and copied/reposted clips.\n\n"
                "**Review weekly.** Compare median views per post, average watch time, completion rate, shares per 1,000 viewers, and follows per 1,000 viewers. Keep the formats that improve watch time and shares; change one variable at a time.\n\n"
                "**Next step:** tell me your business type, audience, and current weekly posting schedule and I can tailor the post ideas. This is a locally generated starter plan; Facebook analytics access is not connected here, so it does not use your account's actual performance data."
            )
        elif intent in ("CREATE_CONTENT", "CREATE_JOB"):
            generated = generate_ai_content(
                command=command,
                intent=intent,
                platform="general",
                business_name=business_name,
                content_type=("job vacancy" if intent == "CREATE_JOB" else "social media content"),
            )
            generated_body = generated["body"]
            if user[3] == "super_admin" or not user[5]:
                assistant_response = "I generated a draft, but it cannot be saved without a company workspace."
            else:
                pending_tool = {"type": "content", "body": generated_body,
                                "content_type": "job vacancy" if intent == "CREATE_JOB" else "social media post"}
                assistant_response = "Saving your generated content for review…"
        elif intent == "SEND_EMAIL":
            if not user_can_compose_company_email(user):
                assistant_response = "The company administrator has not granted you email compose permission. No email draft was created or sent."
            else:
                sender_details = email_sender_details(user)
                found_recipients = re.findall(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", command, flags=re.IGNORECASE)
                recipient = found_recipients[0].lower() if found_recipients else ""
                try:
                    generated = generate_email_draft(
                        command,
                        business_name=sender_details["company_name"],
                        sender_name=sender_details["sender_name"],
                        sender_email=sender_details["sender_email"],
                        sender_role=sender_details["sender_role"],
                        sender_job_title=sender_details["sender_job_title"],
                        company_name=sender_details["company_name"],
                        recipient_email=recipient,
                    )
                except (RuntimeError, ValueError) as exc:
                    app.logger.warning("AI assistant email generation failed (%s)", type(exc).__name__)
                    assistant_response = f"Email drafting failed: {str(exc)[:300]}"
                else:
                    email_text = with_business_email_signature(generated["body"], user)
                    pending_tool = {
                        "type": "gmail",
                        "body": email_text,
                        "subject": generated["subject"],
                        "recipient": recipient or None,
                        "sender_identity": email_sender_identity(user)[0],
                        "sender_email": sender_details["sender_email"],
                    }
                    assistant_response = "Saving an email draft for your review…"
        elif intent == "REPLY_COMMENT":
            generated = generate_comment_reply(command, business_name=business_name)
            assistant_response = generated["reply"]
        elif intent in ("SECURITY_CHECK", "ANALYTICS"):
            if user[3] != "tenant_admin":
                assistant_response = "This business report is available to the CEO account."
            elif intent == "SECURITY_CHECK":
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute("""
                            SELECT event_type, severity, description, created_at
                            FROM security_events WHERE tenant_id = %s
                              AND created_at >= NOW() - INTERVAL '30 days'
                            ORDER BY created_at DESC LIMIT 100
                        """, (user[5],))
                        events = cursor.fetchall()
                failed_logins = sum(row[0] == "login_failed" for row in events)
                severe = sum(row[1] in ("medium", "high", "critical") for row in events)
                assistant_response = (
                    f"In the last 30 days, the workspace recorded {len(events)} security events, "
                    f"including {failed_logins} failed login attempts and {severe} events marked medium or higher. "
                    "This is application login monitoring only; it does not determine whether an account was compromised."
                )
            else:
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute("""
                            SELECT
                                (SELECT COUNT(*) FROM content_drafts WHERE tenant_id = %s),
                                (SELECT COUNT(*) FROM scheduled_posts WHERE tenant_id = %s AND status IN ('scheduled','pending_approval')),
                                (SELECT COUNT(*) FROM scheduled_posts WHERE tenant_id = %s AND status = 'published'),
                                (SELECT COUNT(*) FROM content_drafts WHERE tenant_id = %s AND status = 'pending_approval')
                        """, (user[5], user[5], user[5], user[5]))
                        metrics = cursor.fetchone()
                assistant_response = (
                    f"Workspace records: {metrics[0]} content drafts, {metrics[1]} scheduled or pending posts, "
                    f"{metrics[2]} posts marked published, and {metrics[3]} drafts awaiting approval. "
                    "Live follower reach and engagement require connected platform APIs."
                )
        elif intent == "SCREEN_CV":
            assistant_response = (
                "For a fair keyword comparison, provide the CV text and the required skills in the request. "
                "Any comparison is informational only and must not make a hiring decision."
            )
        else:
            assistant_response = generate_with_qwen(
                command=command,
                intent=intent,
                platform="general business assistant",
                business_name=business_name
            )

        with get_connection() as connection:
            with connection.cursor() as cursor:
                if pending_tool and pending_tool["type"] == "content":
                    cursor.execute("""INSERT INTO content_drafts
                        (tenant_id, created_by, title, content_type, platform, content, status)
                        VALUES (%s,%s,%s,%s,'general',%s,'draft') RETURNING id""",
                        (user[5], user[0], command[:200], pending_tool["content_type"], pending_tool["body"]))
                    draft_id = cursor.fetchone()[0]
                    cursor.execute("""INSERT INTO audit_logs
                        (tenant_id, actor_user_id, actor_role, action, resource_type, resource_id, description)
                        VALUES (%s,%s,%s,'content.saved','content_draft',%s,%s)""",
                        (user[5], user[0], user[3], str(draft_id), "AI assistant created a direct-publishing draft"))
                    action_result = {"tool": "content_draft", "record_id": draft_id, "status": "draft"}
                    assistant_response = f"I saved this content as draft #{draft_id}. It is ready to publish directly without CEO approval.\n\n{pending_tool['body']}"
                elif pending_tool and pending_tool["type"] == "gmail":
                    cursor.execute("""INSERT INTO gmail_email_history
                        (tenant_id, created_by, sender_identity, sender_email, recipient_email, subject, body_text, status)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,'DRAFT') RETURNING id""",
                        (user[5], user[0], pending_tool["sender_identity"], pending_tool["sender_email"],
                         pending_tool["recipient"],
                         pending_tool["subject"], pending_tool["body"]))
                    email_id = cursor.fetchone()[0]
                    action_result = {"tool": "gmail_draft", "record_id": email_id, "status": "DRAFT"}
                    recipient_label = pending_tool["recipient"] or "a recipient you choose"
                    assistant_response = f"I saved email draft #{email_id} for {recipient_label}. It has not been sent. Review the recipient, subject, body, and automatic signature in Gmail before confirming delivery.\n\n{pending_tool['body']}"
                cursor.execute("""
                    INSERT INTO messages
                        (conversation_id, tenant_id, user_id, sender, content, intent, confidence)
                    VALUES (%s, %s, %s, 'user', %s, %s, %s)
                """, (
                    conversation_id,
                    user[5],
                    user[0],
                    command,
                    intent,
                    round(confidence, 2)
                ))
                cursor.execute("""
                    INSERT INTO messages
                        (conversation_id, tenant_id, user_id, sender, content, intent, confidence)
                    VALUES (%s, %s, %s, 'assistant', %s, %s, %s)
                """, (
                    conversation_id,
                    user[5],
                    user[0],
                    assistant_response,
                    intent,
                    round(confidence, 2)
                ))
                cursor.execute("""
                    UPDATE conversations
                    SET updated_at = NOW()
                    WHERE id = %s
                """, (conversation_id,))

        return jsonify({
            "success": True,
            "command": command,
            "conversation_id": conversation_id,
            "intent": intent,
            "confidence": round(confidence, 2),
            "routing_method": routing_method,
            "assistant_response": assistant_response,
            "message": assistant_response,
            "model": LLM_MODEL,
            "action_result": action_result,
            "action_executed": bool(action_result),
            "requires_approval": True
        }), 200

    except Exception:
        app.logger.exception(
            "AI assistant processing failed."
        )

        return jsonify({
            "success": False,
            "message": (
                "Unable to process your request. "
                "Check whether your local Qwen server is running."
            )
        }), 502


# ==================================================
# PRIVATE TENANT MEDIA LIBRARY
# ==================================================

@app.route("/api/media/ai-image", methods=["POST"])
def generate_local_ai_image():
    user, error = require_active_workspace()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    prompt = str(data.get("prompt") or "").strip()
    if not 3 <= len(prompt) <= 1000:
        return jsonify({"success": False, "message": "Enter an image prompt of 3 to 1000 characters."}), 400
    base_url = os.getenv("LOCAL_IMAGE_API_URL", "").strip().rstrip("/")
    if not base_url:
        return jsonify({
            "success": False,
            "error_code": "IMAGE_MODEL_NOT_CONFIGURED",
            "message": "Local image generation is not configured. Set LOCAL_IMAGE_API_URL to a compatible AUTOMATIC1111-compatible image API.",
        }), 503
    if urlparse(base_url).hostname not in {"127.0.0.1", "localhost", "::1"}:
        return jsonify({
            "success": False,
            "error_code": "IMAGE_API_NOT_LOCAL",
            "message": "The configured image API host is not a local address.",
        }), 503
    try:
        probe = urllib.request.Request(f"{base_url}/sdapi/v1/options", method="GET")
        with urllib.request.urlopen(probe, timeout=5) as response:
            if response.status != 200:
                raise urllib.error.URLError("Image API is not reachable")
        payload = json.dumps({
            "prompt": prompt,
            "negative_prompt": "text, watermark, logo, deformed, blurry",
            "width": 1024,
            "height": 1024,
            "steps": 20,
            "cfg_scale": 7,
            "sampler_name": "Euler a",
            "batch_size": 1,
            "n_iter": 1,
        }).encode("utf-8")
        generate_request = urllib.request.Request(
            f"{base_url}/sdapi/v1/txt2img",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(generate_request, timeout=180) as response:
            generated = json.loads(response.read().decode("utf-8"))
        images = generated.get("images") or []
        if not images:
            return jsonify({"success": False, "message": "The local image API returned no image."}), 502
        image_bytes = base64.b64decode(images[0].split(",", 1)[-1])
        if len(image_bytes) > 50 * 1024 * 1024:
            return jsonify({"success": False, "message": "Generated image exceeds the 50 MB media limit."}), 413
        image_id = uuid.uuid4()
        storage_name = f"{image_id.hex}.png"
        (UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
        (UPLOAD_DIR / storage_name).write_bytes(image_bytes)
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    INSERT INTO media_assets
                        (id, tenant_id, uploaded_by, storage_name, original_name, mime_type, file_size)
                    VALUES (%s, %s, %s, %s, %s, 'image/png', %s)
                """, (
                    image_id, user[5], user[0], storage_name,
                    "ai-generated-image.png", len(image_bytes),
                ))
        return jsonify({"success": True, "media": {
            "id": str(image_id),
            "name": "ai-generated-image.png",
            "url": f"/api/media/{image_id}",
        }})
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError):
        return jsonify({
            "success": False,
            "error_code": "LOCAL_IMAGE_API_UNAVAILABLE",
            "message": "No reachable compatible local image generator was found at LOCAL_IMAGE_API_URL.",
        }), 503


@app.route("/api/media/upload", methods=["POST"])
def upload_media_asset():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] == "super_admin":
        return jsonify({"success": False, "message": "A company workspace is required."}), 400
    uploaded = request.files.get("file")
    if not uploaded or not uploaded.filename:
        return jsonify({"success": False, "message": "Choose an image or video first."}), 400

    original_name = secure_filename(uploaded.filename)[:255]
    extension = Path(original_name).suffix.lower()
    expected_type = ALLOWED_MEDIA_TYPES.get(extension)
    if not expected_type:
        return jsonify({"success": False, "message": "Supported files: JPG, PNG, WEBP, GIF, MP4, MOV and WEBM."}), 415
    if uploaded.mimetype and uploaded.mimetype not in {expected_type, "application/octet-stream"}:
        return jsonify({"success": False, "message": "The selected file type does not match its extension."}), 415
    signature = uploaded.stream.read(16)
    uploaded.stream.seek(0)
    valid_signature = (
        (extension in {".jpg", ".jpeg"} and signature.startswith(b"\xff\xd8\xff")) or
        (extension == ".png" and signature.startswith(b"\x89PNG\r\n\x1a\n")) or
        (extension == ".webp" and signature.startswith(b"RIFF") and signature[8:12] == b"WEBP") or
        (extension == ".gif" and signature.startswith((b"GIF87a", b"GIF89a"))) or
        (extension in {".heic", ".heif"} and signature[4:8] == b"ftyp" and signature[8:12] in {b"heic", b"heix", b"mif1", b"msf1"}) or
        (extension in {".mp4", ".mov"} and signature[4:8] == b"ftyp") or
        (extension == ".webm" and signature.startswith(b"\x1a\x45\xdf\xa3"))
    )
    if not valid_signature:
        return jsonify({"success": False, "message": "The file content does not match a supported image or video."}), 415

    asset_id = uuid.uuid4()
    storage_name = f"{asset_id.hex}{extension}"
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    destination = UPLOAD_DIR / storage_name
    try:
        uploaded.save(destination)
        file_size = destination.stat().st_size
        if file_size <= 0 or file_size > 50 * 1024 * 1024:
            destination.unlink(missing_ok=True)
            return jsonify({"success": False, "message": "Each media file must be between 1 byte and 50 MB."}), 413
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    INSERT INTO media_assets
                        (id, tenant_id, uploaded_by, storage_name, original_name, mime_type, file_size)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                """, (asset_id, user[5], user[0], storage_name, original_name, expected_type, file_size))
    except Exception:
        destination.unlink(missing_ok=True)
        app.logger.exception("Media upload failed")
        return jsonify({"success": False, "message": "Upload failed. Check the database migration and available storage."}), 500

    return jsonify({"success": True, "media": {
        "id": str(asset_id), "name": original_name, "mime_type": expected_type,
        "size": file_size, "url": f"/api/media/{asset_id}"
    }}), 201


@app.route("/api/media/<uuid:asset_id>/trim", methods=["POST"])
def trim_video_asset(asset_id):
    user, error = require_active_workspace()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    try:
        start_seconds = float(data.get("start_seconds"))
        end_seconds = float(data.get("end_seconds"))
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "Enter valid start and end times in seconds."}), 400
    if (not math.isfinite(start_seconds) or not math.isfinite(end_seconds) or
            start_seconds < 0 or end_seconds <= start_seconds or end_seconds - start_seconds > 600):
        return jsonify({"success": False, "message": "Choose a valid trim range of up to 10 minutes."}), 400

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT storage_name, original_name, mime_type
                FROM media_assets WHERE id=%s AND tenant_id=%s
            """, (asset_id, user[5]))
            source = cursor.fetchone()
    if not source or not str(source[2] or "").startswith("video/"):
        return jsonify({"success": False, "message": "The video is not available in this company workspace."}), 404
    storage_name = str(source[0] or "")
    if Path(storage_name).name != storage_name:
        app.logger.error("Invalid media storage reference for asset %s", asset_id)
        return jsonify({"success": False, "message": "The stored video reference is invalid."}), 500
    source_path = UPLOAD_DIR / storage_name
    if not source_path.is_file():
        return jsonify({"success": False, "message": "The source video file is unavailable."}), 404

    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    if not ffmpeg_path or not ffprobe_path:
        return jsonify({"success": False, "message": "Video trimming requires FFmpeg and ffprobe on the server."}), 503
    try:
        probe = subprocess.run(
            [ffprobe_path, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(source_path)],
            capture_output=True, text=True, timeout=20, check=True,
        )
        duration = float(probe.stdout.strip())
    except (subprocess.SubprocessError, ValueError, OSError):
        app.logger.warning("Video metadata probe failed for asset %s", asset_id)
        return jsonify({"success": False, "message": "The video duration could not be read. Check the file format."}), 422
    if not math.isfinite(duration) or end_seconds > duration + 0.05:
        return jsonify({"success": False, "message": "The selected end time exceeds the video duration."}), 400

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    output_id = uuid.uuid4()
    output_name = f"{output_id.hex}.mp4"
    output_path = UPLOAD_DIR / output_name
    try:
        subprocess.run(
            [
                ffmpeg_path, "-hide_banner", "-loglevel", "error", "-y",
                "-ss", f"{start_seconds:.3f}", "-i", str(source_path),
                "-t", f"{end_seconds - start_seconds:.3f}",
                "-map", "0:v:0", "-map", "0:a?", "-c:v", "libx264",
                "-preset", "veryfast", "-crf", "22", "-c:a", "aac",
                "-b:a", "128k", "-movflags", "+faststart", str(output_path),
            ],
            capture_output=True, text=True, timeout=180, check=True,
        )
        file_size = output_path.stat().st_size
        if file_size <= 0 or file_size > 50 * 1024 * 1024:
            output_path.unlink(missing_ok=True)
            return jsonify({"success": False, "message": "The trimmed video is empty or exceeds the 50 MB media limit."}), 413
        output_original_name = f"{Path(secure_filename(source[1])).stem}-trimmed.mp4"[:255]
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    INSERT INTO media_assets
                        (id, tenant_id, uploaded_by, storage_name, original_name, mime_type, file_size)
                    VALUES (%s, %s, %s, %s, %s, 'video/mp4', %s)
                """, (output_id, user[5], user[0], output_name, output_original_name, file_size))
    except subprocess.TimeoutExpired:
        output_path.unlink(missing_ok=True)
        return jsonify({"success": False, "message": "Video trimming exceeded the processing time limit. Try a shorter clip."}), 504
    except subprocess.CalledProcessError:
        output_path.unlink(missing_ok=True)
        app.logger.warning("FFmpeg could not trim media asset %s", asset_id)
        return jsonify({"success": False, "message": "FFmpeg could not process this video. Check its codec and try another file."}), 422
    except Exception:
        output_path.unlink(missing_ok=True)
        app.logger.exception("Video trim failed for media asset %s", asset_id)
        return jsonify({"success": False, "message": "The trimmed video could not be saved to the media library."}), 500

    return jsonify({"success": True, "media": {
        "id": str(output_id), "name": output_original_name, "mime_type": "video/mp4",
        "size": file_size, "url": f"/api/media/{output_id}"
    }}), 201



@app.route("/api/media/public/<uuid:asset_id>", methods=["GET"])
def serve_signed_instagram_media(asset_id):
    """Serve JPEG or MP4/MOV media to Meta using a short-lived, tenant-bound signature."""
    try:
        tenant_id = request.args.get("tenant", "")
        expires = int(request.args.get("expires", "0"))
        signature = request.args.get("signature", "")
        now = int(datetime.now(timezone.utc).timestamp())

        if not tenant_id or not signature or expires < now or expires > now + 3600:
            return jsonify({"success": False}), 403

        message = f"{asset_id}:{tenant_id}:{expires}".encode()
        expected = hmac.new(
            str(app.secret_key).encode(), message, hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(expected, signature):
            return jsonify({"success": False}), 403

        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT storage_name, mime_type
                    FROM media_assets
                    WHERE id = %s AND tenant_id = %s
                """, (asset_id, tenant_id))
                record = cursor.fetchone()

        allowed_public_mimes = {"image/jpeg", "video/mp4", "video/quicktime"}
        if not record or record[1] not in allowed_public_mimes:
            return jsonify({"success": False}), 404

        path = UPLOAD_DIR / record[0]
        if not path.is_file():
            return jsonify({"success": False}), 404

        response = send_from_directory(
            UPLOAD_DIR, record[0], mimetype=record[1],
            as_attachment=False, conditional=True
        )
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
    except (ValueError, TypeError):
        return jsonify({"success": False}), 403


@app.route("/api/media/bgm/import", methods=["POST"])
def import_bgm_link():
    user, error = require_active_workspace()
    if error:
        return error
    data = get_request_data()
    if not isinstance(data, dict):
        return jsonify({"success": False, "message": "Provide a valid BGM URL."}), 400
    raw_url = str(data.get("url") or "").strip()
    parsed = urllib.parse.urlparse(raw_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return jsonify({"success": False, "message": "Enter a valid HTTP or HTTPS audio or YouTube URL."}), 400

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    is_youtube = parsed.hostname and (
        parsed.hostname.endswith("youtube.com") or parsed.hostname.endswith("youtu.be")
    )
    audio_id = uuid.uuid4()
    audio_name = f"{audio_id.hex}.mp3"
    output_path = UPLOAD_DIR / audio_name
    try:
        if is_youtube:
            yt_dlp = shutil.which("yt-dlp")
            if not yt_dlp:
                return jsonify({
                    "success": False,
                    "error_code": "YTDLP_NOT_INSTALLED",
                    "message": "YouTube import requires yt-dlp and FFmpeg on this server.",
                }), 503
            subprocess.run([
                yt_dlp, "-x", "--audio-format", "mp3",
                "--postprocessor-args", "-b:a 128k",
                "-o", str(output_path), raw_url,
            ], capture_output=True, text=True, timeout=300, check=True)
        else:
            req = urllib.request.Request(raw_url, headers={"User-Agent": "AI-Business-OS/1.0"})
            with urllib.request.urlopen(req, timeout=30) as response:
                content_type = response.headers.get("Content-Type", "").lower()
                if "audio/" not in content_type and not raw_url.lower().endswith(
                    (".mp3", ".wav", ".m4a", ".aac", ".ogg")
                ):
                    return jsonify({
                        "success": False,
                        "message": "The URL does not appear to provide an audio file.",
                    }), 415
                with open(output_path, "wb") as target:
                    shutil.copyfileobj(response, target, length=1024 * 1024)
        if not output_path.is_file() or output_path.stat().st_size <= 0:
            output_path.unlink(missing_ok=True)
            return jsonify({"success": False, "message": "The BGM link returned no usable audio."}), 422
        file_size = output_path.stat().st_size
        original_name = "imported-bgm.mp3"
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    INSERT INTO media_assets
                        (id, tenant_id, uploaded_by, storage_name, original_name, mime_type, file_size)
                    VALUES (%s, %s, %s, %s, %s, 'audio/mpeg', %s)
                """, (audio_id, user[5], user[0], audio_name, original_name, file_size))
        return jsonify({"success": True, "media": {
            "id": str(audio_id),
            "name": original_name,
            "url": f"/api/media/{audio_id}",
        }})
    except subprocess.TimeoutExpired:
        output_path.unlink(missing_ok=True)
        return jsonify({"success": False, "message": "BGM import exceeded the processing time limit."}), 504
    except subprocess.CalledProcessError:
        output_path.unlink(missing_ok=True)
        return jsonify({"success": False, "message": "The BGM link could not be converted to MP3."}), 422
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError):
        output_path.unlink(missing_ok=True)
        return jsonify({"success": False, "message": "The BGM URL could not be reached."}), 502


@app.route("/api/media/<uuid:asset_id>/process", methods=["POST"])
def process_video_asset(asset_id):
    user, error = require_active_workspace()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    operation = str(data.get("operation") or "").strip().lower()
    if operation not in {"split", "transform", "arrange", "bgm"}:
        return jsonify({"success": False, "message": "Choose a supported video operation."}), 400
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT storage_name, original_name, mime_type
                FROM media_assets WHERE id=%s AND tenant_id=%s
            """, (asset_id, user[5]))
            source = cursor.fetchone()
    if not source or not str(source[2] or "").startswith("video/"):
        return jsonify({"success": False, "message": "The video is not available in this company workspace."}), 404
    storage_name = str(source[0] or "")
    if Path(storage_name).name != storage_name:
        return jsonify({"success": False, "message": "The stored video reference is invalid."}), 500
    source_path = UPLOAD_DIR / storage_name
    if not source_path.is_file():
        return jsonify({"success": False, "message": "The source video file is unavailable."}), 404
    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    if not ffmpeg_path or not ffprobe_path:
        return jsonify({"success": False, "message": "Video processing requires FFmpeg and ffprobe on the server."}), 503
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    try:
        probe = subprocess.run(
            [ffprobe_path, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(source_path)],
            capture_output=True, text=True, timeout=20, check=True,
        )
        duration = float(probe.stdout.strip())
    except (subprocess.SubprocessError, ValueError, OSError):
        return jsonify({"success": False, "message": "The video duration could not be read."}), 422
    if operation == "bgm":
        raw_audio_id = data.get("audio_media_id")
        try:
            audio_id = uuid.UUID(str(raw_audio_id))
        except (ValueError, AttributeError):
            return jsonify({"success": False, "message": "Upload or select a valid audio file."}), 400
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT storage_name, mime_type FROM media_assets
                    WHERE id=%s AND tenant_id=%s
                """, (audio_id, user[5]))
                audio = cursor.fetchone()
        if not audio or not str(audio[1] or "").startswith("audio/"):
            return jsonify({"success": False, "message": "The selected background audio is unavailable."}), 404
        audio_name = str(audio[0] or "")
        if Path(audio_name).name != audio_name:
            return jsonify({"success": False, "message": "The background audio reference is invalid."}), 500
        audio_path = UPLOAD_DIR / audio_name
        if not audio_path.is_file():
            return jsonify({"success": False, "message": "The background audio file is missing."}), 404
        volume = data.get("volume", 35)
        try:
            volume = max(0.0, min(1.0, float(volume) / 100.0))
        except (TypeError, ValueError):
            volume = 0.35
        output_id = uuid.uuid4()
        output_name = f"{output_id.hex}.mp4"
        output_path = UPLOAD_DIR / output_name
        try:
            subprocess.run([
                ffmpeg_path, "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(source_path), "-stream_loop", "-1", "-i", str(audio_path),
                "-filter_complex",
                f"[1:a]volume={volume:.2f}[bgm];[0:a][bgm]amix=inputs=2:duration=first:dropout_transition=2[a]",
                "-map", "0:v:0", "-map", "[a]", "-t", f"{duration:.3f}",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart", str(output_path),
            ], capture_output=True, text=True, timeout=180, check=True)
            file_size = output_path.stat().st_size
            if file_size <= 0:
                output_path.unlink(missing_ok=True)
                return jsonify({"success": False, "message": "FFmpeg created an empty video."}), 422
            original_name = f"{Path(secure_filename(source[1])).stem}-bgm.mp4"[:255]
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("""
                        INSERT INTO media_assets
                            (id, tenant_id, uploaded_by, storage_name, original_name, mime_type, file_size)
                        VALUES (%s, %s, %s, %s, %s, 'video/mp4', %s)
                    """, (output_id, user[5], user[0], output_name, original_name, file_size))
            return jsonify({"success": True, "media": {
                "id": str(output_id), "name": original_name, "url": f"/api/media/{output_id}"
            }})
        except subprocess.TimeoutExpired:
            output_path.unlink(missing_ok=True)
            return jsonify({"success": False, "message": "Adding background music exceeded the time limit."}), 504
        except subprocess.CalledProcessError:
            output_path.unlink(missing_ok=True)
            return jsonify({"success": False, "message": "FFmpeg could not merge the selected background audio."}), 422
    if operation == "arrange":
        media_ids = data.get("media_ids")
        if not isinstance(media_ids, list) or not 1 <= len(media_ids) <= 20:
            return jsonify({"success": False, "message": "Provide between 1 and 20 ordered clips."}), 400
        clip_paths = []
        with get_connection() as connection:
            with connection.cursor() as cursor:
                for raw_id in media_ids:
                    try:
                        clip_id = uuid.UUID(str(raw_id))
                    except (ValueError, AttributeError):
                        return jsonify({"success": False, "message": "One or more clip IDs are invalid."}), 400
                    cursor.execute("""
                        SELECT storage_name, mime_type FROM media_assets
                        WHERE id=%s AND tenant_id=%s
                    """, (clip_id, user[5]))
                    clip = cursor.fetchone()
                    if not clip or not str(clip[1] or "").startswith("video/"):
                        return jsonify({"success": False, "message": "One or more clips are unavailable in this workspace."}), 404
                    clip_name = str(clip[0] or "")
                    if Path(clip_name).name != clip_name:
                        return jsonify({"success": False, "message": "A clip has an invalid stored reference."}), 500
                    clip_path = UPLOAD_DIR / clip_name
                    if not clip_path.is_file():
                        return jsonify({"success": False, "message": "A clip file is missing."}), 404
                    clip_paths.append(clip_path)
        output_id = uuid.uuid4()
        output_name = f"{output_id.hex}.mp4"
        output_path = UPLOAD_DIR / output_name
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as concat_file:
                for clip_path in clip_paths:
                    escaped_path = str(clip_path).replace("'", "'\\''")
                    concat_file.write(f"file '{escaped_path}'\n")
                concat_name = concat_file.name
            subprocess.run(
                [ffmpeg_path, "-hide_banner", "-loglevel", "error", "-y",
                 "-f", "concat", "-safe", "0", "-i", concat_name,
                 "-vf", "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2",
                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
                 "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(output_path)],
                capture_output=True, text=True, timeout=300, check=True,
            )
            Path(concat_name).unlink(missing_ok=True)
            file_size = output_path.stat().st_size
            if file_size <= 0:
                output_path.unlink(missing_ok=True)
                return jsonify({"success": False, "message": "FFmpeg created an empty arranged video."}), 422
            original_name = f"arranged-{output_id.hex[:8]}.mp4"
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("""
                        INSERT INTO media_assets
                            (id, tenant_id, uploaded_by, storage_name, original_name, mime_type, file_size)
                        VALUES (%s, %s, %s, %s, %s, 'video/mp4', %s)
                    """, (output_id, user[5], user[0], output_name, original_name, file_size))
            return jsonify({"success": True, "media": {
                "id": str(output_id), "name": original_name, "url": f"/api/media/{output_id}"
            }})
        except subprocess.TimeoutExpired:
            output_path.unlink(missing_ok=True)
            return jsonify({"success": False, "message": "Clip arrangement exceeded the processing time limit."}), 504
        except subprocess.CalledProcessError:
            output_path.unlink(missing_ok=True)
            return jsonify({"success": False, "message": "FFmpeg could not arrange these clips."}), 422
    if operation == "split":
        split_at = data.get("split_at")
        try:
            split_at = float(split_at)
        except (TypeError, ValueError):
            return jsonify({"success": False, "message": "Enter a valid split time."}), 400
        if not math.isfinite(split_at) or not 0.1 <= split_at < duration:
            return jsonify({"success": False, "message": "The split time must be inside the video."}), 400
        created = []
        stems = (
            ("part-1", 0.0, split_at),
            ("part-2", split_at, duration - split_at),
        )
        try:
            for stem, start, length in stems:
                output_id = uuid.uuid4()
                output_name = f"{output_id.hex}.mp4"
                output_path = UPLOAD_DIR / output_name
                subprocess.run(
                    [ffmpeg_path, "-hide_banner", "-loglevel", "error", "-y",
                     "-ss", f"{start:.3f}", "-i", str(source_path),
                     "-t", f"{length:.3f}", "-map", "0:v:0", "-map", "0:a?",
                     "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
                     "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
                     str(output_path)],
                    capture_output=True, text=True, timeout=180, check=True,
                )
                file_size = output_path.stat().st_size
                if file_size <= 0:
                    output_path.unlink(missing_ok=True)
                    return jsonify({"success": False, "message": "FFmpeg created an empty clip."}), 422
                original_name = f"{Path(secure_filename(source[1])).stem}-{stem}.mp4"[:255]
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute("""
                            INSERT INTO media_assets
                                (id, tenant_id, uploaded_by, storage_name, original_name, mime_type, file_size)
                            VALUES (%s, %s, %s, %s, %s, 'video/mp4', %s)
                        """, (output_id, user[5], user[0], output_name, original_name, file_size))
                created.append({"id": str(output_id), "name": original_name})
            return jsonify({"success": True, "clips": created})
        except subprocess.TimeoutExpired:
            return jsonify({"success": False, "message": "Split processing exceeded the time limit."}), 504
        except subprocess.CalledProcessError:
            return jsonify({"success": False, "message": "FFmpeg could not split this video."}), 422

    volume = data.get("volume", 100)
    try:
        volume = max(0.0, min(2.0, float(volume) / 100.0))
    except (TypeError, ValueError):
        volume = 1.0
    aspect = str(data.get("aspect") or "original")
    filters = []
    ratios = {"1:1": (1, 1), "4:5": (4, 5), "16:9": (16, 9), "9:16": (9, 16)}
    if aspect in ratios:
        rw, rh = ratios[aspect]
        filters.append(f"scale={rw * 360}:{rh * 360}:force_original_aspect_ratio=decrease")
        filters.append(f"pad={rw * 360}:{rh * 360}:(ow-iw)/2:(oh-ih)/2")
    subtitle = str(data.get("subtitle") or "").strip()[:300]
    if subtitle:
        escaped = subtitle.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
        filters.append(
            f"drawtext=text='{escaped}':x=(w-text_w)/2:y=h-64:"
            "fontsize=30:fontcolor=white:borderw=3:bordercolor=black"
        )
    vf = ",".join(filters) if filters else None
    af = f"volume={volume:.2f}" if volume != 1.0 else None
    output_id = uuid.uuid4()
    output_name = f"{output_id.hex}.mp4"
    output_path = UPLOAD_DIR / output_name
    command = [ffmpeg_path, "-hide_banner", "-loglevel", "error", "-y", "-i", str(source_path)]
    if vf:
        command += ["-vf", vf]
    if af:
        command += ["-af", af]
    command += ["-map", "0:v:0", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "22", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(output_path)]
    try:
        subprocess.run(command, capture_output=True, text=True, timeout=180, check=True)
        file_size = output_path.stat().st_size
        if file_size <= 0:
            output_path.unlink(missing_ok=True)
            return jsonify({"success": False, "message": "FFmpeg created an empty video."}), 422
        original_name = f"{Path(secure_filename(source[1])).stem}-edited.mp4"[:255]
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    INSERT INTO media_assets
                        (id, tenant_id, uploaded_by, storage_name, original_name, mime_type, file_size)
                    VALUES (%s, %s, %s, %s, %s, 'video/mp4', %s)
                """, (output_id, user[5], user[0], output_name, original_name, file_size))
        return jsonify({"success": True, "media": {
            "id": str(output_id), "name": original_name, "url": f"/api/media/{output_id}"
        }})
    except subprocess.TimeoutExpired:
        output_path.unlink(missing_ok=True)
        return jsonify({"success": False, "message": "Video processing exceeded the time limit."}), 504
    except subprocess.CalledProcessError:
        output_path.unlink(missing_ok=True)
        return jsonify({"success": False, "message": "FFmpeg could not apply the selected video changes."}), 422


@app.route("/api/media/<uuid:asset_id>", methods=["GET", "DELETE"])
def serve_private_media(asset_id):
    user = get_authenticated_user()
    if not user or user[4] != "active" or user[3] == "super_admin" or not user[5]:
        return jsonify({"success": False, "message": "Authentication required."}), 401
    if request.method == "DELETE":
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    DELETE FROM media_assets asset
                    WHERE id = %s AND tenant_id = %s AND uploaded_by = %s
                      AND NOT EXISTS (
                          SELECT 1 FROM content_draft_media link WHERE link.asset_id = asset.id
                      )
                      AND NOT EXISTS (
                          SELECT 1 FROM media_editor_projects project
                          WHERE project.source_media_id = asset.id OR project.output_media_id = asset.id
                      )
                    RETURNING storage_name
                """, (asset_id, user[5], user[0]))
                deleted = cursor.fetchone()
        if not deleted:
            return jsonify({"success": False, "message": "Media is attached to a draft or is not available to this account."}), 409
        (UPLOAD_DIR / deleted[0]).unlink(missing_ok=True)
        return jsonify({"success": True})
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT storage_name, mime_type FROM media_assets
                WHERE id = %s AND tenant_id = %s
            """, (asset_id, user[5]))
            record = cursor.fetchone()
    if not record:
        return jsonify({"success": False, "message": "Media not found."}), 404
    path = UPLOAD_DIR / record[0]
    if not path.is_file():
        return jsonify({"success": False, "message": "Media file is unavailable."}), 404
    response = send_from_directory(UPLOAD_DIR, record[0], mimetype=record[1], as_attachment=False, conditional=True)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.route("/api/media/<uuid:asset_id>/remove-background", methods=["POST"])
def remove_media_background(asset_id):
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] == "super_admin" or not user[5]:
        return jsonify({"success": False, "message": "A company workspace is required."}), 400

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT storage_name, original_name, mime_type
                FROM media_assets WHERE id=%s AND tenant_id=%s
            """, (asset_id, user[5]))
            source = cursor.fetchone()
    if not source or not str(source[2] or "").startswith("image/"):
        return jsonify({"success": False, "message": "The image is not available in this company workspace."}), 404

    storage_name = str(source[0] or "")
    if Path(storage_name).name != storage_name:
        app.logger.error("Invalid media storage reference for asset %s", asset_id)
        return jsonify({"success": False, "message": "The stored image reference is invalid."}), 500
    source_path = UPLOAD_DIR / storage_name
    if not source_path.is_file():
        return jsonify({"success": False, "message": "The source image file is unavailable."}), 404
    try:
        with source_path.open("rb") as source_file:
            source_bytes = source_file.read(50 * 1024 * 1024 + 1)
    except OSError:
        app.logger.exception("Unable to read media asset %s for background removal", asset_id)
        return jsonify({"success": False, "message": "The source image could not be read."}), 500
    if not source_bytes or len(source_bytes) > 50 * 1024 * 1024:
        return jsonify({"success": False, "message": "The source image must be between 1 byte and 50 MB."}), 413

    service_url = urllib.parse.urlparse(REMBG_API_URL)
    if (
        service_url.scheme != "http"
        or service_url.hostname not in {"127.0.0.1", "::1"}
        or service_url.username
        or service_url.password
        or service_url.path != "/api/remove"
    ):
        app.logger.error("REMBG_API_URL must target the local rembg /api/remove endpoint")
        return jsonify({"success": False, "message": "The local background-removal service is not configured safely."}), 503

    boundary = f"----AIBusinessOS{secrets.token_hex(16)}"
    suffix_by_type = {
        "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp",
        "image/gif": ".gif",
    }
    image_suffix = suffix_by_type.get(str(source[2]).lower())
    if not image_suffix:
        return jsonify({"success": False, "message": "Background removal supports JPEG, PNG, WebP, and GIF images."}), 415
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="source{image_suffix}"\r\n'
        f"Content-Type: {source[2]}\r\n\r\n"
    ).encode("ascii") + source_bytes + (
        f"\r\n--{boundary}\r\n"
        'Content-Disposition: form-data; name="model"\r\n\r\n'
        f"u2net\r\n--{boundary}--\r\n"
    ).encode("ascii")
    upstream_request = urllib.request.Request(
        REMBG_API_URL,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *_args, **_kwargs):
                return None

        opener = urllib.request.build_opener(NoRedirectHandler())
        with opener.open(upstream_request, timeout=300) as upstream:
            output_bytes = upstream.read(50 * 1024 * 1024 + 1)
            output_type = upstream.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
    except urllib.error.HTTPError as exc:
        app.logger.warning("Local background-removal service returned HTTP %s", exc.code)
        return jsonify({"success": False, "message": f"Background removal failed (local service HTTP {exc.code})."}), 502
    except (urllib.error.URLError, TimeoutError, socket.timeout):
        app.logger.warning("Local background-removal service is unavailable for asset %s", asset_id)
        return jsonify({"success": False, "message": "The local background-removal service is unavailable or timed out."}), 503
    except OSError:
        app.logger.exception("Background-removal service request failed for asset %s", asset_id)
        return jsonify({"success": False, "message": "The local background-removal service request failed."}), 502

    valid_png = (
        output_type == "image/png"
        and len(output_bytes) <= 50 * 1024 * 1024
        and len(output_bytes) >= 45
        and output_bytes.startswith(b"\x89PNG\r\n\x1a\n")
        and output_bytes[12:16] == b"IHDR"
    )
    if valid_png:
        width, height = struct.unpack(">II", output_bytes[16:24])
        color_type = output_bytes[25]
        valid_png = (
            0 < width <= 30000 and 0 < height <= 30000
            and width * height <= 30000000 and color_type in {4, 6}
            and b"IEND" in output_bytes[-16:]
        )
    if not valid_png:
        app.logger.warning("Local background-removal service returned an invalid or non-transparent PNG")
        return jsonify({"success": False, "message": "The background-removal service returned an invalid image."}), 502

    output_id = uuid.uuid4()
    output_name = f"{output_id.hex}.png"
    output_path = UPLOAD_DIR / output_name
    original_name = f"{Path(secure_filename(source[1])).stem}-background-removed.png"[:255]
    try:
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(output_bytes)
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    INSERT INTO media_assets
                        (id, tenant_id, uploaded_by, storage_name, original_name, mime_type, file_size)
                    VALUES (%s, %s, %s, %s, %s, 'image/png', %s)
                """, (output_id, user[5], user[0], output_name, original_name, len(output_bytes)))
    except Exception:
        output_path.unlink(missing_ok=True)
        app.logger.exception("Unable to save background-removed media asset %s", asset_id)
        return jsonify({"success": False, "message": "The background-removed image could not be saved."}), 500

    return jsonify({"success": True, "media": {
        "id": str(output_id), "name": original_name, "mime_type": "image/png",
        "size": len(output_bytes), "url": f"/api/media/{output_id}"
    }}), 201


def validate_editor_state(value):
    if not isinstance(value, dict):
        raise ValueError("Editor state must be a JSON object.")
    allowed_fields = {
        "brightness", "contrast", "saturation", "rotation", "flip_x",
        "crop_x", "crop_y", "crop_width", "crop_height", "overlay_text",
        "start_seconds", "end_seconds", "overlay_color", "overlay_x", "overlay_y",
        "background_color", "filter_preset", "shapes",
        "aspect_preset", "resize_width", "resize_height", "watermark_text",
    }
    if set(value) - allowed_fields:
        raise ValueError("Editor state contains unsupported properties.")
    for field in ("brightness", "contrast", "saturation"):
        if field in value and (
            isinstance(value[field], bool) or not isinstance(value[field], (int, float))
            or not math.isfinite(value[field]) or not 0 <= value[field] <= 200
        ):
            raise ValueError(f"{field.replace('_', ' ').capitalize()} must be between 0 and 200.")
    if "rotation" in value and (
        isinstance(value["rotation"], bool) or not isinstance(value["rotation"], int)
        or value["rotation"] not in {0, 90, 180, 270}
    ):
        raise ValueError("Rotation must be 0, 90, 180, or 270 degrees.")
    if "flip_x" in value and not isinstance(value["flip_x"], bool):
        raise ValueError("Horizontal flip must be true or false.")
    for field in ("crop_x", "crop_y", "crop_width", "crop_height"):
        if field in value and (
            isinstance(value[field], bool) or not isinstance(value[field], int)
            or not 0 <= value[field] <= 100000
            or field in {"crop_width", "crop_height"} and value[field] < 1
        ):
            raise ValueError("Crop dimensions must be whole pixel values within the supported range.")
    if "overlay_text" in value and (
        not isinstance(value["overlay_text"], str) or len(value["overlay_text"]) > 120
    ):
        raise ValueError("Overlay text must be 120 characters or fewer.")
    if "watermark_text" in value and (
        not isinstance(value["watermark_text"], str) or len(value["watermark_text"]) > 120
    ):
        raise ValueError("Watermark text must be 120 characters or fewer.")
    if "aspect_preset" in value and value["aspect_preset"] not in {
        "original", "1:1", "4:5", "16:9", "9:16"
    }:
        raise ValueError("Unsupported aspect ratio preset.")
    for field in ("resize_width", "resize_height"):
        if field in value and (
            isinstance(value[field], bool) or not isinstance(value[field], int)
            or not 0 <= value[field] <= 16384
        ):
            raise ValueError("Resize dimensions must be whole pixel values from 1 to 16384.")
    for field in ("overlay_color", "background_color"):
        if field in value and value[field] not in ("", None) and (
            not isinstance(value[field], str)
            or not re.fullmatch(r"#[0-9A-Fa-f]{6}", value[field])
        ):
            raise ValueError(f"{field.replace('_', ' ').capitalize()} must be a six-digit hex color.")
    for field in ("overlay_x", "overlay_y"):
        if field in value and (
            isinstance(value[field], bool) or not isinstance(value[field], (int, float))
            or not math.isfinite(value[field]) or not 0 <= value[field] <= 100
        ):
            raise ValueError(f"{field.replace('_', ' ').capitalize()} must be between 0 and 100.")
    if "filter_preset" in value and value["filter_preset"] not in {
        "none", "grayscale", "sepia", "vivid", "noir", "blur"
    }:
        raise ValueError("Unsupported image filter preset.")
    if "shapes" in value:
        shapes = value["shapes"]
        if not isinstance(shapes, list) or len(shapes) > 20:
            raise ValueError("Shapes must be a list of at most 20 items.")
        for index, shape in enumerate(shapes):
            if not isinstance(shape, dict):
                raise ValueError(f"Shape {index + 1} must be an object.")
            if set(shape) - {"type", "color", "x", "y", "width", "height"}:
                raise ValueError(f"Shape {index + 1} contains unsupported properties.")
            if shape.get("type") not in {"rectangle", "circle"}:
                raise ValueError(f"Shape {index + 1} has an unsupported type.")
            if "color" not in shape or not isinstance(shape["color"], str) or not re.fullmatch(
                r"#[0-9A-Fa-f]{6}", shape["color"]
            ):
                raise ValueError(f"Shape {index + 1} color must be a six-digit hex value.")
            for field in ("x", "y", "width", "height"):
                if field not in shape or isinstance(shape[field], bool) or not isinstance(
                    shape[field], (int, float)
                ) or not math.isfinite(shape[field]) or not 0 <= shape[field] <= 100:
                    raise ValueError(f"Shape {index + 1} {field} must be between 0 and 100.")
            if shape["width"] < 1 or shape["height"] < 1:
                raise ValueError(f"Shape {index + 1} dimensions must be greater than zero.")
    for field in ("start_seconds", "end_seconds"):
        if field in value and (
            isinstance(value[field], bool) or not isinstance(value[field], (int, float))
            or not math.isfinite(value[field]) or not 0 <= value[field] <= 86400
        ):
            raise ValueError("Video trim times must be finite values between 0 and 86400 seconds.")
    try:
        encoded = json.dumps(value, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("Editor state contains unsupported values.") from exc
    if len(encoded) > 20000:
        raise ValueError("Editor state must be 20 KB or smaller.")
    return encoded


def parse_editor_asset_id(value, field_name, optional=False):
    if optional and value in (None, ""):
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError(f"{field_name} must be a valid media asset ID.") from exc


@app.route("/api/media/editor-projects", methods=["GET", "POST"])
def media_editor_projects():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] == "super_admin" or not user[5]:
        return jsonify({"success": False, "message": "A company workspace is required."}), 400

    if request.method == "GET":
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT id, title, media_type, source_media_id, output_media_id, updated_at
                    FROM media_editor_projects WHERE tenant_id=%s
                    ORDER BY updated_at DESC LIMIT 100
                """, (user[5],))
                rows = cursor.fetchall()
        return jsonify({"success": True, "projects": [{
            "id": str(row[0]), "title": row[1], "media_type": row[2],
            "source_media_id": str(row[3]),
            "output_media_id": str(row[4]) if row[4] else None,
            "updated_at": row[5].isoformat(),
        } for row in rows]})

    data = request.get_json(silent=True) or {}
    title = str(data.get("title") or "").strip()[:200]
    media_type = str(data.get("media_type") or "").strip().lower()
    if not title or media_type not in {"image", "video"}:
        return jsonify({"success": False, "message": "Provide a project title and choose image or video."}), 400
    try:
        source_id = parse_editor_asset_id(data.get("source_media_id"), "Source media")
        output_id = parse_editor_asset_id(data.get("output_media_id"), "Output media", optional=True)
        edit_state = validate_editor_state(data.get("edit_state", {}))
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400

    with get_connection() as connection:
        with connection.cursor() as cursor:
            asset_ids = [source_id] + ([output_id] if output_id else [])
            cursor.execute("""
                SELECT id, mime_type FROM media_assets
                WHERE tenant_id=%s AND id=ANY(%s)
            """, (user[5], asset_ids))
            assets = {row[0]: row[1] for row in cursor.fetchall()}
            if source_id not in assets:
                return jsonify({"success": False, "message": "The source media is not available in this company workspace."}), 404
            if output_id and output_id not in assets:
                return jsonify({"success": False, "message": "The output media is not available in this company workspace."}), 404
            expected_prefix = "image/" if media_type == "image" else "video/"
            if not str(assets[source_id]).startswith(expected_prefix):
                return jsonify({"success": False, "message": "The source media type does not match the project type."}), 400
            if output_id and not str(assets[output_id]).startswith(expected_prefix):
                return jsonify({"success": False, "message": "The output media type does not match the project type."}), 400
            project_id = uuid.uuid4()
            cursor.execute("""
                INSERT INTO media_editor_projects
                    (id, tenant_id, created_by, title, media_type, source_media_id, output_media_id, edit_state)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
            """, (project_id, user[5], user[0], title, media_type, source_id, output_id, edit_state))
    return jsonify({"success": True, "project_id": str(project_id), "message": "Editor project saved."}), 201


@app.route("/api/media/editor-projects/<uuid:project_id>", methods=["GET", "PATCH"])
def media_editor_project(project_id):
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] == "super_admin" or not user[5]:
        return jsonify({"success": False, "message": "A company workspace is required."}), 400

    if request.method == "GET":
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT id, created_by, title, media_type, source_media_id,
                           output_media_id, edit_state, updated_at
                    FROM media_editor_projects WHERE id=%s AND tenant_id=%s
                """, (project_id, user[5]))
                row = cursor.fetchone()
        if not row:
            return jsonify({"success": False, "message": "Editor project not found."}), 404
        return jsonify({"success": True, "project": {
            "id": str(row[0]), "title": row[2], "media_type": row[3],
            "source_media_id": str(row[4]),
            "output_media_id": str(row[5]) if row[5] else None,
            "edit_state": row[6], "updated_at": row[7].isoformat(),
        }})

    data = request.get_json(silent=True) or {}
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT created_by, title, media_type, source_media_id, output_media_id, edit_state
                FROM media_editor_projects WHERE id=%s AND tenant_id=%s FOR UPDATE
            """, (project_id, user[5]))
            row = cursor.fetchone()
            if not row:
                return jsonify({"success": False, "message": "Editor project not found."}), 404
            if row[0] != user[0] and user[3] != "tenant_admin":
                return jsonify({"success": False, "message": "You do not have permission to edit this project."}), 403
            title = str(data.get("title", row[1]) or "").strip()[:200]
            if not title:
                return jsonify({"success": False, "message": "Project title cannot be empty."}), 400
            try:
                source_id = parse_editor_asset_id(
                    data.get("source_media_id", row[3]), "Source media"
                )
            except ValueError as exc:
                return jsonify({"success": False, "message": str(exc)}), 400
            if source_id != row[3]:
                cursor.execute("""
                    SELECT id, mime_type FROM media_assets
                    WHERE id=%s AND tenant_id=%s
                """, (source_id, user[5]))
                source_asset = cursor.fetchone()
                if not source_asset:
                    return jsonify({"success": False, "message": "The source media is not available in this company workspace."}), 404
                expected_prefix = "image/" if row[2] == "image" else "video/"
                if not str(source_asset[1]).startswith(expected_prefix):
                    return jsonify({"success": False, "message": "The source media type does not match the project type."}), 400
            output_value = data.get("output_media_id", row[4])
            try:
                output_id = parse_editor_asset_id(output_value, "Output media", optional=True)
                edit_state = validate_editor_state(data.get("edit_state", row[5]))
            except ValueError as exc:
                return jsonify({"success": False, "message": str(exc)}), 400
            if output_id:
                cursor.execute("SELECT id, mime_type FROM media_assets WHERE id=%s AND tenant_id=%s", (output_id, user[5]))
                output_asset = cursor.fetchone()
                if not output_asset:
                    return jsonify({"success": False, "message": "The output media is not available in this company workspace."}), 404
                expected_prefix = "image/" if row[2] == "image" else "video/"
                if not str(output_asset[1]).startswith(expected_prefix):
                    return jsonify({"success": False, "message": "The output media type does not match the project type."}), 400
            cursor.execute("""
                UPDATE media_editor_projects
                SET title=%s, source_media_id=%s, output_media_id=%s,
                    edit_state=%s::jsonb, updated_at=NOW()
                WHERE id=%s AND tenant_id=%s
            """, (title, source_id, output_id, edit_state, project_id, user[5]))
    return jsonify({"success": True, "project_id": str(project_id), "message": "Editor project updated."})


# ==================================================
# 12. AI CONTENT STUDIO API
# ==================================================

@app.route("/api/posters/generate", methods=["POST"])
def generate_poster_api():
    user = get_authenticated_user()
    if not user or user[4] != "active":
        return jsonify({"success": False, "message": "Please log in with an active account."}), 401
    data = get_request_data()
    if not isinstance(data, dict):
        return jsonify({"success": False, "message": "A JSON object is required."}), 400
    try:
        content = generate_poster_content(
            category=str(data.get("category") or ""),
            description=str(data.get("description") or ""),
            company_name=str(data.get("company_name") or ""),
            location=str(data.get("location") or ""),
            contact=str(data.get("contact") or ""),
        )
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        app.logger.warning("Poster brief generation failed: %s", exc)
        return jsonify({"success": False, "message": "The local poster content service is unavailable."}), 503
    return jsonify({"success": True, "poster": content})


def _resolve_poster_media(asset_id, tenant_id):
    if not asset_id:
        return None
    try:
        media_uuid = uuid.UUID(str(asset_id))
    except (ValueError, AttributeError):
        return None
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT storage_name, mime_type FROM media_assets
                WHERE id=%s AND tenant_id=%s
            """, (media_uuid, tenant_id))
            row = cursor.fetchone()
    if not row or not str(row[0] or "").strip():
        return None
    return UPLOAD_DIR / str(row[0])


@app.route("/api/posters/render", methods=["POST"])
def render_poster_api():
    user = get_authenticated_user()
    if not user or user[4] != "active":
        return jsonify({"success": False, "message": "Please log in with an active account."}), 401
    data = get_request_data()
    if not isinstance(data, dict):
        return jsonify({"success": False, "message": "A JSON object is required."}), 400
    poster = data.get("poster")
    if not isinstance(poster, dict):
        return jsonify({"success": False, "message": "Provide editable poster text."}), 400
    size = str(data.get("size") or "square").lower()
    layout = str(data.get("layout") or poster.get("layout_type") or "corporate_split").lower()
    export_format = str(data.get("format") or "png").lower()
    if size not in {"square", "portrait", "story", "landscape"}:
        return jsonify({"success": False, "message": "Unsupported poster size."}), 400
    if export_format not in {"png", "jpg"}:
        return jsonify({"success": False, "message": "Export format must be PNG or JPG."}), 400

    valid_layouts = {
        "corporate_split", "full_background", "modern_hiring",
        "grand_opening", "product_promotion",
    }
    if layout not in valid_layouts:
        layout = "corporate_split"

    background_path = _resolve_poster_media(data.get("background_media_id"), user[5])
    if not background_path:
        background_name = str(data.get("background_name") or "").strip()
        candidate = (PROJECT_DIR / "AI_ML_LAB" / "poster_generator" / "assets" / f"{background_name}.png")
        if candidate.is_file():
            background_path = candidate
    logo_path = _resolve_poster_media(data.get("logo_media_id"), user[5])
    output_id = uuid.uuid4()
    extension = "jpg" if export_format == "jpg" else "png"
    output_name = f"{output_id.hex}.{extension}"
    output_path = UPLOAD_DIR / output_name
    try:
        renderer = PosterRenderer(PROJECT_DIR / "AI_ML_LAB" / "poster_generator" / "assets")
        renderer.render(
            output_path,
            poster,
            layout=layout,
            aspect=size,
            background_path=background_path,
            logo_path=logo_path,
            export_format=export_format,
        )
        file_size = output_path.stat().st_size
        mime_type = "image/jpeg" if export_format == "jpg" else "image/png"
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    INSERT INTO media_assets
                        (id, tenant_id, uploaded_by, storage_name, original_name, mime_type, file_size)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                """, (
                    output_id, user[5], user[0], output_name,
                    f"poster-{size}.{extension}", mime_type, file_size,
                ))
    except Exception as exc:
        output_path.unlink(missing_ok=True)
        app.logger.exception("Poster rendering failed")
        return jsonify({"success": False, "message": f"Poster rendering failed: {exc}"}), 500
    return jsonify({
        "success": True,
        "media": {
            "id": str(output_id),
            "name": f"poster-{size}.{extension}",
            "url": f"/api/media/{output_id}",
        },
    })


@app.route("/api/posters/backgrounds", methods=["GET"])
def list_poster_backgrounds():
    user = get_authenticated_user()
    if not user or user[4] != "active":
        return jsonify({"success": False, "message": "Please log in first."}), 401
    renderer = PosterRenderer(PROJECT_DIR / "AI_ML_LAB" / "poster_generator" / "assets")
    backgrounds = []
    for path in sorted(renderer.assets_dir.glob("*.png")):
        backgrounds.append({
            "name": path.stem.replace("_", " ").title(),
            "key": path.stem,
            "url": f"/poster-assets/{path.name}",
        })
    return jsonify({"success": True, "backgrounds": backgrounds})


@app.route("/poster-assets/<path:name>")
def serve_poster_asset(name):
    assets_dir = PROJECT_DIR / "AI_ML_LAB" / "poster_generator" / "assets"
    return send_from_directory(assets_dir, name)


@app.route("/api/ai/generate-content", methods=["POST"])
def generate_content_api():

    # AUTHENTICATION
    user = get_authenticated_user()

    if not user:
        return jsonify({
            "success": False,
            "message": "Please log in first."
        }), 401

    if user[4] != "active":
        return jsonify({
            "success": False,
            "message": "Your account is not active."
        }), 403

    if user[3] != "super_admin":
        if user[5] is None or user[8] != "active":
            return jsonify({
                "success": False,
                "message": "Your company workspace is not active."
            }), 403

    # INPUT VALIDATION
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "message": "Invalid JSON request."
        }), 400

    prompt = data.get("prompt")
    content_type = data.get(
        "content_type",
        "social media post"
    )
    platforms = data.get("platforms")

    if not isinstance(prompt, str) or not prompt.strip():
        return jsonify({
            "success": False,
            "message": "Please enter a content request."
        }), 400

    prompt = prompt.strip()

    if len(prompt) > 2000:
        return jsonify({
            "success": False,
            "message": "Your prompt is too long."
        }), 400

    if not isinstance(content_type, str):
        return jsonify({
            "success": False,
            "message": "Invalid content type."
        }), 400

    if not isinstance(platforms, list) or not platforms:
        return jsonify({
            "success": False,
            "message": "Select at least one platform."
        }), 400

    allowed_platforms = {
        "facebook",
        "instagram",
        "tiktok"
    }

    if any(
        not isinstance(platform, str)
        for platform in platforms
    ):
        return jsonify({
            "success": False,
            "message": "Invalid platform selection."
        }), 400

    platforms = [
        platform.strip().lower()
        for platform in platforms
    ]

    if any(
        platform not in allowed_platforms
        for platform in platforms
    ):
        return jsonify({
            "success": False,
            "message": "One or more platforms are unsupported."
        }), 400

    platforms = list(dict.fromkeys(platforms))

    scheduled_at = None
    schedule_input = data.get("scheduled_at")
    if schedule_input:
        try:
            scheduled_at = datetime.fromisoformat(str(schedule_input).replace("Z", "+00:00"))
            if scheduled_at.tzinfo is None:
                scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
            if scheduled_at <= datetime.now(timezone.utc):
                return jsonify({"success": False, "message": "Choose a future date and time."}), 400
        except ValueError:
            return jsonify({"success": False, "message": "Choose a valid schedule date and time."}), 400

    content_type = content_type.strip()[:100]

    if not content_type:
        return jsonify({
            "success": False,
            "message": "Please select a content type."
        }), 400

    extra_details = data.get("extra_details", "")
    if not isinstance(extra_details, str) or len(extra_details) > 5000:
        return jsonify({
            "success": False,
            "message": "Additional details must be text of 5000 characters or fewer."
        }), 400
    extra_details = extra_details.strip()
    media_description = data.get("media_description", "")
    if not isinstance(media_description, str) or len(media_description) > 1200:
        return jsonify({"success": False, "message": "Media description must be 1200 characters or fewer."}), 400
    if media_description.strip():
        extra_details = (extra_details + "\n\nUser description of attached media: " + media_description.strip()).strip()
    media_ids = data.get("media_ids", [])
    if not isinstance(media_ids, list) or len(media_ids) > 8:
        return jsonify({"success": False, "message": "Attach no more than 8 media files."}), 400
    try:
        media_ids = list(dict.fromkeys(uuid.UUID(str(value)) for value in media_ids))
    except (ValueError, TypeError, AttributeError):
        return jsonify({"success": False, "message": "One or more media references are invalid."}), 400

    if media_ids:
        if user[3] == "super_admin" or not user[5]:
            return jsonify({"success": False, "message": "A company workspace is required for media."}), 400
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT id, original_name, mime_type, file_size FROM media_assets
                    WHERE tenant_id = %s AND id = ANY(%s)
                """, (user[5], media_ids))
                media_rows = cursor.fetchall()
                media_details = {row[0]: row[1:] for row in media_rows}
                found_media = set(media_details)
        if found_media != set(media_ids):
            return jsonify({"success": False, "message": "An attached file is unavailable in this workspace. Upload it again."}), 400

    # USE OUR OWN TRAINED ML MODEL
    classifier_command = (
        f"Create a {content_type}. {prompt}"
    )

    try:
        intent, confidence = classify_command(classifier_command)
        intent, _routing_method = route_workflow_intent(classifier_command, intent)

        if intent not in (
            "CREATE_CONTENT",
            "CREATE_JOB"
        ):
            return jsonify({
                "success": False,
                "intent": intent,
                "confidence": round(confidence, 2),
                "message": (
                    "The trained ML model did not recognize "
                    "this as a content-generation request. "
                    "Try describing the request more clearly."
                )
            }), 422

        business_name = user[7] or user[6] or ""

        drafts = []

        # GENERATE A SEPARATE DRAFT FOR EACH PLATFORM
        for platform in platforms:

            generated = generate_ai_content(
                command=prompt,
                intent=intent,
                platform=platform,
                business_name=business_name,
                extra_details=extra_details,
                content_type=content_type,
            )

            drafts.append({
                "platform": platform,
                "content": generated["body"],
                "draft": generated,
            })

        if user[3] != "super_admin" and user[5] is not None:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    for draft in drafts:
                        cursor.execute("""
                            INSERT INTO content_drafts
                                (tenant_id, created_by, title, content_type, platform, content,
                                 platforms, scheduled_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                            RETURNING id
                        """, (
                            user[5],
                            user[0],
                            prompt[:200],
                            content_type,
                            draft["platform"],
                            draft["content"],
                            json.dumps(platforms),
                            scheduled_at,
                        ))
                        draft["id"] = cursor.fetchone()[0]
                        if scheduled_at:
                            cursor.execute("""INSERT INTO scheduled_posts
                                (tenant_id, created_by, draft_id, title, platform, content, scheduled_at, status)
                                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                                (user[5], user[0], draft["id"], prompt[:200], draft["platform"], draft["content"], scheduled_at,
                                 "pending_approval"))
                        if media_ids:
                            cursor.executemany("""
                                INSERT INTO content_draft_media (draft_id, asset_id, tenant_id)
                                VALUES (%s, %s, %s)
                                ON CONFLICT DO NOTHING
                            """, [(draft["id"], asset_id, user[5]) for asset_id in media_ids])
                            draft["media"] = [
                                {"id": str(asset_id), "name": media_details[asset_id][0],
                                 "mime_type": media_details[asset_id][1],
                                 "size": media_details[asset_id][2],
                                 "url": f"/api/media/{asset_id}"}
                                for asset_id in media_ids
                            ]

        return jsonify({
            "success": True,
            "intent": intent,
            "confidence": round(confidence, 2),
            "drafts": drafts,
            "model": LLM_MODEL,
            "action_executed": False,
            "requires_approval": True,
            "message": "Content generated successfully."
        }), 200

    except Exception:
        app.logger.exception(
            "Content generation API failed."
        )

        return jsonify({
            "success": False,
            "message": (
                "Unable to generate content. "
                "Check that your local Qwen server is running."
            )
        }), 502


# ==================================================
# PERSISTENT CONVERSATIONS AND MESSAGES
# ==================================================

@app.route("/api/conversations", methods=["GET"])
def list_conversations():
    user, error = require_active_workspace()
    if error:
        return error

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT c.id, c.title, c.updated_at,
                       (SELECT content FROM messages m
                        WHERE m.conversation_id = c.id
                        ORDER BY m.created_at DESC LIMIT 1)
                FROM conversations c
                WHERE c.user_id = %s
                  AND (c.tenant_id = %s OR c.tenant_id IS NULL)
                ORDER BY c.updated_at DESC
                LIMIT 100
            """, (user[0], user[5]))
            rows = cursor.fetchall()

    return jsonify({
        "success": True,
        "conversations": [{
            "id": row[0],
            "title": row[1],
            "updated_at": row[2].isoformat() if row[2] else None,
            "last_message": row[3]
        } for row in rows]
    })


@app.route("/api/conversations", methods=["POST"])
def create_conversation():
    user, error = require_active_workspace()
    if error:
        return error

    data = get_request_data()
    title = str(data.get("title") or "New conversation").strip()[:120]

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                INSERT INTO conversations (tenant_id, user_id, title)
                VALUES (%s, %s, %s)
                RETURNING id, title, created_at
            """, (user[5], user[0], title))
            row = cursor.fetchone()

    return jsonify({
        "success": True,
        "conversation": {
            "id": row[0],
            "title": row[1],
            "created_at": row[2].isoformat()
        }
    }), 201


@app.route("/api/conversations/<int:conversation_id>", methods=["GET"])
def get_conversation(conversation_id):
    user, error = require_active_workspace()
    if error:
        return error

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT id, title
                FROM conversations
                WHERE id = %s AND user_id = %s
                  AND (tenant_id = %s OR tenant_id IS NULL)
            """, (conversation_id, user[0], user[5]))
            conversation = cursor.fetchone()

            if not conversation:
                return jsonify({"success": False, "message": "Conversation not found."}), 404

            cursor.execute("""
                SELECT id, sender, content, intent, confidence, created_at
                FROM messages
                WHERE conversation_id = %s
                ORDER BY created_at ASC, id ASC
            """, (conversation_id,))
            message_rows = cursor.fetchall()

    return jsonify({
        "success": True,
        "conversation": {"id": conversation[0], "title": conversation[1]},
        "messages": [{
            "id": row[0],
            "sender": row[1],
            "text": row[2],
            "intent": row[3],
            "confidence": float(row[4]) if row[4] is not None else None,
            "created_at": row[5].isoformat() if row[5] else None
        } for row in message_rows]
    })


@app.route("/api/conversations/<int:conversation_id>", methods=["PATCH"])
def rename_conversation(conversation_id):
    user, error = require_active_workspace()
    if error:
        return error
    title = str(get_request_data().get("title") or "").strip()[:120]
    if not title:
        return jsonify({"success": False, "message": "A conversation title is required."}), 400

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                UPDATE conversations
                SET title = %s, updated_at = NOW()
                WHERE id = %s AND user_id = %s
                  AND (tenant_id = %s OR tenant_id IS NULL)
                RETURNING id
            """, (title, conversation_id, user[0], user[5]))
            if not cursor.fetchone():
                return jsonify({"success": False, "message": "Conversation not found."}), 404

    return jsonify({"success": True, "title": title})


@app.route("/api/conversations/<int:conversation_id>", methods=["DELETE"])
def delete_conversation(conversation_id):
    user, error = require_active_workspace()
    if error:
        return error

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                DELETE FROM conversations
                WHERE id = %s AND user_id = %s
                  AND (tenant_id = %s OR tenant_id IS NULL)
                RETURNING id
            """, (conversation_id, user[0], user[5]))
            if not cursor.fetchone():
                return jsonify({"success": False, "message": "Conversation not found."}), 404

    return jsonify({"success": True})


# ==================================================
# CONTENT DRAFTS AND CALENDAR
# ==================================================

@app.route("/api/content/drafts", methods=["GET"])
def list_content_drafts():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] == "super_admin":
        return jsonify({"success": True, "drafts": []})

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT id, title, content_type, platform, content, status,
                       rejection_reason, created_at, updated_at,
                       platforms, scheduled_at, created_by,
                       approved_by, approved_at, changes_requested,
                       (SELECT COALESCE(json_agg(json_build_object(
                           'id', media_assets.id::text,
                           'name', media_assets.original_name,
                           'mime_type', media_assets.mime_type,
                           'url', '/api/media/' || media_assets.id::text
                       )), '[]'::json)
                        FROM content_draft_media
                        JOIN media_assets ON media_assets.id = content_draft_media.asset_id
                        WHERE content_draft_media.draft_id = content_drafts.id)
                FROM content_drafts
                WHERE tenant_id = %s
                  AND (%s = 'tenant_admin' OR created_by = %s)
                  AND (%s IS NULL OR status = %s)
                ORDER BY updated_at DESC
                LIMIT 200
            """, (user[5], user[3], user[0], request.args.get("status"), request.args.get("status")))
            rows = cursor.fetchall()

    return jsonify({"success": True, "drafts": [{
        "id": row[0], "title": row[1], "content_type": row[2],
        "platform": row[3], "content": row[4], "status": row[5],
        "rejection_reason": row[6], "media": row[15] or [],
        "platforms": row[9] or ([row[3]] if row[3] and row[3] != "general" else []),
        "scheduled_at": row[10].isoformat() if row[10] else None,
        "created_by": row[11],
        "approved_by": row[12],
        "approved_at": row[13].isoformat() if row[13] else None,
        "changes_requested": row[14],
        "created_at": row[7].isoformat(), "updated_at": row[8].isoformat()
    } for row in rows]})


@app.route("/api/content/drafts", methods=["POST"])
def create_content_draft():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] == "super_admin":
        return jsonify({"success": False, "message": "A tenant workspace is required."}), 400
    if user[3] not in {"tenant_admin", "super_admin"}:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                permission = load_employee_content_permission(cursor, user[5], user[0])
        if not permission:
            return jsonify({"success": False, "message": "An active employee account was not found."}), 403
        if not permission[2]:
            return jsonify({"success": False, "message": "You do not have permission to create content."}), 403

    data = get_request_data()
    title = str(data.get("title") or "Untitled draft").strip()[:200]
    content_type = str(data.get("content_type") or "social media post").strip()[:100]
    platform = str(data.get("platform") or "general").strip().lower()[:30]
    content = str(data.get("content") or "").strip()
    if not content or len(content) > 20000:
        return jsonify({"success": False, "message": "Draft content must be between 1 and 20000 characters."}), 400

    platforms = data.get("platforms")
    legacy_single_platform = platforms is None
    if legacy_single_platform:
        platforms = [platform]
    allowed_platforms = {"facebook", "instagram", "tiktok"}
    if (
        not isinstance(platforms, list) or not platforms
        or (not legacy_single_platform and (
            len(platforms) > 3
            or any(not isinstance(item, str) or item.strip().lower() not in allowed_platforms for item in platforms)
        ))
    ):
        return jsonify({"success": False, "message": "Select one or more supported platforms."}), 400
    if any(not isinstance(item, str) for item in platforms):
        return jsonify({"success": False, "message": "Invalid platform selection."}), 400
    platforms = list(dict.fromkeys(item.strip().lower() for item in platforms))

    media_ids = data.get("media_ids", [])
    if not isinstance(media_ids, list) or len(media_ids) > 8:
        return jsonify({"success": False, "message": "Attach no more than 8 media files."}), 400
    try:
        media_ids = list(dict.fromkeys(uuid.UUID(str(value)) for value in media_ids))
    except (ValueError, TypeError, AttributeError):
        return jsonify({"success": False, "message": "One or more media references are invalid."}), 400
    if media_ids and (user[3] == "super_admin" or not user[5]):
        return jsonify({"success": False, "message": "A company workspace is required for media."}), 400

    with get_connection() as connection:
        with connection.cursor() as cursor:
            if media_ids:
                cursor.execute("""
                    SELECT id FROM media_assets
                    WHERE tenant_id=%s AND id=ANY(%s)
                """, (user[5], media_ids))
                if {row[0] for row in cursor.fetchall()} != set(media_ids):
                    return jsonify({"success": False, "message": "An attached media file is unavailable in this workspace."}), 404

            drafts = []
            for selected_platform in platforms:
                cursor.execute("""
                    INSERT INTO content_drafts
                        (tenant_id, created_by, title, content_type, platform, content,
                         platforms, scheduled_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                    RETURNING id, status, created_at
                """, (
                    user[5], user[0], title, content_type, selected_platform, content,
                    json.dumps(platforms),
                    data.get("scheduled_at"),
                ))
                row = cursor.fetchone()
                drafts.append({
                    "id": row[0], "platform": selected_platform,
                    "status": row[1], "created_at": row[2].isoformat()
                })
                if media_ids:
                    cursor.executemany("""
                        INSERT INTO content_draft_media (draft_id, asset_id, tenant_id)
                        VALUES (%s, %s, %s)
                        ON CONFLICT DO NOTHING
                    """, [(row[0], asset_id, user[5]) for asset_id in media_ids])

    if legacy_single_platform:
        return jsonify({"success": True, "draft": drafts[0]}), 201
    return jsonify({"success": True, "drafts": drafts}), 201


@app.route("/api/content/drafts/<int:draft_id>", methods=["PATCH"])
def update_content_draft(draft_id):
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] not in {"tenant_admin", "super_admin"}:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                permission = load_employee_content_permission(cursor, user[5], user[0])
        if not permission:
            return jsonify({"success": False, "message": "An active employee account was not found."}), 403
        if not permission[3]:
            return jsonify({"success": False, "message": "You do not have permission to edit drafts."}), 403
    data = get_request_data()
    content = data.get("content")
    title = data.get("title")
    if title is not None and (not isinstance(title, str) or not title.strip() or len(title) > 200):
        return jsonify({"success": False, "message": "Title must be 1 to 200 characters."}), 400
    if content is not None and (not isinstance(content, str) or not content.strip() or len(content) > 20000):
        return jsonify({"success": False, "message": "Content must be 1 to 20000 characters."}), 400

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                UPDATE content_drafts
                SET title = COALESCE(%s, title),
                    content = COALESCE(%s, content),
                    updated_at = NOW()
                WHERE id = %s AND tenant_id = %s
                  AND (%s = 'tenant_admin' OR (created_by = %s AND status IN ('draft', 'rejected')))
                RETURNING id
            """, (
                str(title).strip()[:200] if isinstance(title, str) else None,
                str(content).strip() if isinstance(content, str) else None,
                draft_id,
                user[5],
                user[3],
                user[0]
            ))
            if not cursor.fetchone():
                return jsonify({"success": False, "message": "Draft not found."}), 404

    return jsonify({"success": True})


@app.route("/api/content/drafts/<int:draft_id>", methods=["DELETE"])
def delete_content_draft(draft_id):
    user, error = require_active_workspace()
    if error:
        return error
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                DELETE FROM content_drafts
                WHERE id = %s AND tenant_id = %s
                  AND status NOT IN ('published')
                  AND (%s = 'tenant_admin' OR (created_by = %s AND status IN ('draft', 'rejected')))
                RETURNING id
            """, (draft_id, user[5], user[3], user[0]))
            if not cursor.fetchone():
                return jsonify({"success": False, "message": "Draft not found or cannot be deleted."}), 404
    return jsonify({"success": True})


CONTENT_PLATFORMS = ("facebook", "instagram", "tiktok")


def load_employee_content_permission(cursor, tenant_id, user_id):
    """Load an employee's content permissions, with safe explicit defaults."""
    cursor.execute("""
        SELECT e.id, e.status,
               COALESCE(p.can_create_content, TRUE),
               COALESCE(p.can_edit_drafts, TRUE),
               COALESCE(p.can_publish, TRUE),
               COALESCE(p.require_approval, FALSE),
               COALESCE(p.can_approve_content, FALSE),
               COALESCE(p.assigned_social_accounts, '[]'::jsonb)
        FROM employees e
        LEFT JOIN employee_content_permissions p ON p.employee_id = e.id
        WHERE e.tenant_id=%s AND e.user_id=%s AND e.status='active'
        LIMIT 1
    """, (tenant_id, user_id))
    return cursor.fetchone()


def _assigned_platforms(assigned):
    """Return allowed platforms from an assignment list, or None for unrestricted."""
    if not isinstance(assigned, list) or not assigned:
        return None
    platforms = set()
    for item in assigned:
        if isinstance(item, str):
            value = item.strip().lower()
        elif isinstance(item, dict):
            value = str(item.get("platform") or "").strip().lower()
        else:
            continue
        if value in CONTENT_PLATFORMS:
            platforms.add(value)
    return platforms or None


def _assigned_account_id(assigned, platform):
    """Return a specific connected account ID when one was assigned for the platform."""
    for item in assigned or []:
        if isinstance(item, dict) and str(item.get("platform") or "").strip().lower() == platform:
            account_id = str(item.get("account_id") or "").strip()
            return account_id or None
    return None


def publish_platform_media(cursor, platform, message, media_ids, tenant_id, user_id, fernet):
    """Publish to one platform and return (post_id, error_code, error_message)."""
    platform = str(platform or "").strip().lower()
    try:
        if platform == "facebook":
            post_id = publish_to_facebook(
                cursor=cursor,
                tenant_id=tenant_id,
                message=message,
                media_ids=media_ids,
                fernet=fernet,
                upload_dir=UPLOAD_DIR,
                api_json_fn=integration_api_json,
                api_upload_fn=integration_api_upload_file,
            )
        elif platform == "instagram":
            post_id = publish_to_instagram(
                cursor=cursor,
                tenant_id=tenant_id,
                user_id=user_id,
                caption=message,
                media_ids=media_ids,
                fernet=fernet,
                secret_key=str(app.secret_key),
                upload_dir=UPLOAD_DIR,
                api_json_fn=integration_api_json,
            )
        else:
            raise IntegrationError(
                "UNSUPPORTED_PLATFORM",
                f"{platform.capitalize()} direct publishing is not configured.",
            )
        if not post_id:
            raise IntegrationError("PROVIDER_ERROR", "The provider returned no post ID.")
        return str(post_id), None, None
    except IntegrationError as exc:
        return None, exc.code.lower(), str(exc)[:2000]
    except Exception as exc:
        return None, "provider_publish_failed", str(exc)[:2000]


def publish_draft_platforms(cursor, tenant_id, actor_user_id, draft_id, title, content,
                            media_ids, platforms, scheduled_at):
    """Publish or schedule every platform for a draft, recording per-platform results."""
    platforms = [
        str(platform).strip().lower()
        for platform in platforms
        if str(platform).strip().lower() in CONTENT_PLATFORMS
    ]
    if not platforms:
        raise IntegrationError("UNSUPPORTED_PLATFORM", "Select at least one supported social platform.")

    now = datetime.now(timezone.utc)
    is_scheduled = scheduled_at is not None and scheduled_at > now
    jobs = []

    for platform in platforms:
        idempotency_key = f"draft-{draft_id}-{platform}"
        cursor.execute("""
            INSERT INTO content_publishing_jobs
                (tenant_id, draft_id, platform, idempotency_key, status, scheduled_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, idempotency_key) DO UPDATE
            SET scheduled_at=EXCLUDED.scheduled_at, updated_at=NOW()
            RETURNING id
        """, (
            tenant_id, draft_id, platform, idempotency_key,
            "QUEUED" if is_scheduled else "RUNNING", scheduled_at,
        ))
        job_id = cursor.fetchone()[0]
        jobs.append({
            "platform": platform,
            "job_id": job_id,
            "status": "QUEUED" if is_scheduled else "RUNNING",
        })
        if is_scheduled:
            cursor.execute("""
                INSERT INTO scheduled_posts
                    (tenant_id, created_by, draft_id, title, platform, content,
                     scheduled_at, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'scheduled')
                ON CONFLICT DO NOTHING
            """, (tenant_id, actor_user_id, draft_id, title, platform, content, scheduled_at))
            cursor.execute("""
                UPDATE scheduled_posts
                SET status='scheduled', updated_at=NOW()
                WHERE draft_id=%s AND tenant_id=%s AND status='pending_approval'
            """, (draft_id, tenant_id))

    if is_scheduled:
        return jobs, "scheduled"

    fernet = integration_fernet()
    for job in jobs:
        provider_post_id, error_code, error_message = publish_platform_media(
            cursor, job["platform"], content, media_ids, tenant_id, actor_user_id, fernet
        )
        if error_code:
            error_code = error_code.lower()
        status = "PUBLISHED" if provider_post_id else "FAILED"
        cursor.execute("""
            UPDATE content_publishing_jobs
            SET status=%s, provider_post_id=%s, provider_error_code=%s,
                provider_error_message=%s, last_attempt_at=NOW(), updated_at=NOW(),
                published_at=CASE WHEN %s='PUBLISHED' THEN NOW() ELSE published_at END
            WHERE id=%s AND tenant_id=%s
        """, (
            status, provider_post_id,
            error_code.lower() if error_code else None,
            error_message, status,
            job["job_id"], tenant_id,
        ))
        job.update(
            status=status,
            provider_post_id=provider_post_id,
            error=error_message,
            error_code=error_code,
        )

    published = sum(1 for job in jobs if job["status"] == "PUBLISHED")
    failed = len(jobs) - published
    if published and failed:
        final_status = "partially_published"
    elif published:
        final_status = "published"
    else:
        final_status = "failed"

    for job in jobs:
        if job["status"] == "PUBLISHED":
            cursor.execute("""
                UPDATE scheduled_posts
                SET status='published', published_at=COALESCE(published_at, NOW()),
                    external_post_id=%s, error_message=NULL, updated_at=NOW()
                WHERE draft_id=%s AND tenant_id=%s AND platform=%s
                  AND status IN ('pending_approval', 'scheduled')
            """, (job["provider_post_id"], draft_id, tenant_id, job["platform"]))
        else:
            cursor.execute("""
                UPDATE scheduled_posts
                SET status='failed', error_message=%s, updated_at=NOW()
                WHERE draft_id=%s AND tenant_id=%s AND platform=%s
                  AND status IN ('pending_approval', 'scheduled')
            """, (job.get("error") or "Publishing failed.", draft_id, tenant_id, job["platform"]))

    return jobs, final_status


@app.route("/api/content/drafts/<int:draft_id>/submit", methods=["POST"])
def submit_content_draft(draft_id):
    user, error = require_active_workspace()
    if error:
        return error
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT id, title, content, platform, platforms, scheduled_at,
                       content_type
                FROM content_drafts
                WHERE id=%s AND tenant_id=%s
                  AND (%s='tenant_admin' OR created_by=%s)
                  AND status IN ('draft','rejected','changes_requested')
                FOR UPDATE
            """, (draft_id, user[5], user[3], user[0]))
            result = cursor.fetchone()
            if not result:
                return jsonify({"success": False, "message": "Draft is not in a submittable state."}), 409
            _, title, content, platform, platforms_value, scheduled_at, content_type = result
            platforms = platforms_value if isinstance(platforms_value, list) else []
            if not platforms:
                platforms = [platform] if platform not in (None, "", "general") else []
            platforms = list(dict.fromkeys(
                str(item).strip().lower() for item in platforms
                if str(item).strip().lower() in {"facebook", "instagram", "tiktok"}
            ))
            if not platforms:
                return jsonify({"success": False, "message": "Select at least one supported social platform."}), 400

            cursor.execute("""
                SELECT asset_id FROM content_draft_media
                WHERE draft_id=%s AND tenant_id=%s
                ORDER BY asset_id
            """, (draft_id, user[5]))
            media_ids = [row[0] for row in cursor.fetchall()]

            permission = None
            if user[3] != "tenant_admin":
                permission = load_employee_content_permission(cursor, user[5], user[0])
                if not permission:
                    return jsonify({"success": False, "message": "An active employee account was not found."}), 403
                if not permission[2]:
                    return jsonify({"success": False, "message": "You do not have permission to create content."}), 403
                assigned = permission[7] if isinstance(permission[7], list) else []
                allowed_platforms = _assigned_platforms(assigned)
                if allowed_platforms is not None:
                    platforms = [item for item in platforms if item in allowed_platforms]
                    if not platforms:
                        return jsonify({
                            "success": False,
                            "message": "None of the selected platforms are assigned to your account.",
                        }), 403
                if permission[5]:
                    cursor.execute("""
                        INSERT INTO content_approval_requests
                            (tenant_id, draft_id, submitted_by, status)
                        VALUES (%s, %s, %s, 'PENDING')
                        ON CONFLICT (draft_id) DO UPDATE
                        SET status='PENDING', submitted_by=EXCLUDED.submitted_by,
                            decided_by=NULL, decided_at=NULL, decision_reason=NULL
                        RETURNING id
                    """, (user[5], draft_id, user[0]))
                    cursor.execute("""
                        UPDATE content_drafts
                        SET status='pending_approval', rejection_reason=NULL, updated_at=NOW()
                        WHERE id=%s AND tenant_id=%s
                    """, (draft_id, user[5]))
                    jobs = []
                    for selected_platform in platforms:
                        idempotency_key = f"draft-{draft_id}-{selected_platform}"
                        cursor.execute("""
                            INSERT INTO content_publishing_jobs
                                (tenant_id, draft_id, platform, idempotency_key, status, scheduled_at)
                            VALUES (%s, %s, %s, %s, 'QUEUED', %s)
                            ON CONFLICT (tenant_id, idempotency_key) DO UPDATE
                            SET scheduled_at=EXCLUDED.scheduled_at, updated_at=NOW()
                            RETURNING id
                        """, (user[5], draft_id, selected_platform, idempotency_key, scheduled_at))
                        job_id = cursor.fetchone()[0]
                        jobs.append({
                            "platform": selected_platform,
                            "job_id": job_id,
                            "status": "QUEUED",
                        })
                        if scheduled_at:
                            cursor.execute("""
                                INSERT INTO scheduled_posts
                                    (tenant_id, created_by, draft_id, title, platform, content,
                                     scheduled_at, status)
                                VALUES (%s, %s, %s, %s, %s, %s, %s, 'pending_approval')
                                ON CONFLICT DO NOTHING
                            """, (user[5], user[0], draft_id, title, selected_platform,
                                  content, scheduled_at))
                    cursor.execute("""
                        INSERT INTO audit_logs
                            (tenant_id, actor_user_id, actor_role, action,
                             resource_type, resource_id, description)
                        VALUES (%s, %s, %s, 'content.submitted_for_approval',
                                'content_draft', %s, %s)
                    """, (user[5], user[0], user[3], str(draft_id),
                          f"Submitted for approval on: {', '.join(platforms)}"))
                    return jsonify({
                        "success": True,
                        "status": "pending_approval",
                        "message": "Submitted for approval. You will be notified when a decision is made.",
                        "publishing_jobs": jobs,
                    }), 202
                if not permission[4]:
                    return jsonify({
                        "success": False,
                        "message": "You do not have permission to publish content. Ask your company administrator.",
                    }), 403

            created_jobs = []
            now = datetime.now(timezone.utc)
            is_scheduled = scheduled_at and scheduled_at > now
            for selected_platform in platforms:
                idempotency_key = f"draft-{draft_id}-{selected_platform}"
                cursor.execute("""
                    INSERT INTO content_publishing_jobs
                        (tenant_id, draft_id, platform, idempotency_key,
                         status, scheduled_at)
                    VALUES (%s, %s, %s, %s,
                            %s, %s)
                    ON CONFLICT (tenant_id, idempotency_key) DO UPDATE
                    SET scheduled_at=EXCLUDED.scheduled_at, updated_at=NOW()
                    RETURNING id
                """, (
                    user[5], draft_id, selected_platform, idempotency_key,
                    "QUEUED" if is_scheduled else "RUNNING",
                    scheduled_at,
                ))
                job = cursor.fetchone()
                job_id = job[0]
                created_jobs.append({"platform": selected_platform, "job_id": job_id, "status": "QUEUED" if is_scheduled else "RUNNING"})
                if is_scheduled:
                    cursor.execute("""
                        INSERT INTO scheduled_posts
                            (tenant_id, created_by, draft_id, title, platform, content, scheduled_at, status)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, 'scheduled')
                        ON CONFLICT DO NOTHING
                    """, (user[5], user[0], draft_id, title, selected_platform, content, scheduled_at))

            if not is_scheduled:
                for created_job in created_jobs:
                    selected_platform = created_job["platform"]
                    provider_post_id = None
                    provider_error_code = None
                    provider_error_message = None
                    try:
                        fernet = integration_fernet()
                        if selected_platform == "facebook":
                            provider_post_id = publish_to_facebook(
                                cursor=cursor,
                                tenant_id=user[5],
                                message=content,
                                media_ids=media_ids,
                                fernet=fernet,
                                upload_dir=UPLOAD_DIR,
                                api_json_fn=integration_api_json,
                                api_upload_fn=integration_api_upload_file,
                            )
                        elif selected_platform == "instagram":
                            provider_post_id = publish_to_instagram(
                                cursor=cursor,
                                tenant_id=user[5],
                                user_id=user[0],
                                caption=content,
                                media_ids=media_ids,
                                fernet=fernet,
                                secret_key=str(app.secret_key),
                                upload_dir=UPLOAD_DIR,
                                api_json_fn=integration_api_json,
                            )
                        else:
                            raise IntegrationError(
                                "UNSUPPORTED_PLATFORM",
                                f"{selected_platform.capitalize()} direct publishing is not configured.",
                            )
                        if not provider_post_id:
                            raise IntegrationError("PROVIDER_ERROR", "The provider returned no post ID.")
                    except IntegrationError as exc:
                        provider_error_code = exc.code.lower()
                        provider_error_message = str(exc)[:2000]
                    except Exception as exc:
                        provider_error_code = "provider_publish_failed"
                        provider_error_message = str(exc)[:2000]

                    cursor.execute("""
                        UPDATE content_publishing_jobs
                        SET status=%s, provider_post_id=%s,
                            provider_error_code=%s, provider_error_message=%s,
                            last_attempt_at=NOW(), updated_at=NOW(),
                            published_at=CASE WHEN %s='PUBLISHED' THEN NOW() ELSE published_at END
                        WHERE id=%s AND tenant_id=%s
                    """, (
                        "PUBLISHED" if provider_post_id else "FAILED",
                        provider_post_id,
                        provider_error_code,
                        provider_error_message,
                        "PUBLISHED" if provider_post_id else "FAILED",
                        created_job["job_id"], user[5],
                    ))
                    created_job["status"] = "PUBLISHED" if provider_post_id else "FAILED"
                    if provider_error_message:
                        created_job["error"] = provider_error_message

            statuses = [job["status"] for job in created_jobs]
            final_status = (
                "scheduled" if is_scheduled
                else "published" if "PUBLISHED" in statuses
                else "failed"
            )
            cursor.execute("""
                UPDATE content_drafts
                SET status=%s, rejection_reason=NULL, updated_at=NOW()
                WHERE id=%s AND tenant_id=%s
            """, (final_status, draft_id, user[5]))
            cursor.execute("""
                INSERT INTO audit_logs (tenant_id, actor_user_id, actor_role, action, resource_type, resource_id, description)
                VALUES (%s, %s, %s, 'content.published_or_scheduled', 'content_draft', %s, %s)
            """, (user[5], user[0], user[3], str(draft_id),
                  "Published or scheduled content directly"))
    return jsonify({
        "success": True,
        "status": final_status,
        "publishing_jobs": created_jobs,
    })


@app.route("/api/content/drafts/<int:draft_id>/decision", methods=["POST"])
def decide_content_draft(draft_id):
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] != "tenant_admin":
        with get_connection() as connection:
            with connection.cursor() as cursor:
                permission = load_employee_content_permission(cursor, user[5], user[0])
        if not permission or not permission[6]:
            return jsonify({"success": False, "message": "Approval permission required."}), 403

    data = get_request_data()
    decision = str(data.get("decision") or "").lower()
    if decision not in ("approved", "rejected", "changes_requested"):
        return jsonify({"success": False, "message": "Decision must be approved or rejected."}), 400
    reason = str(data.get("reason") or "").strip()[:2000]
    if decision in ("rejected", "changes_requested") and not reason:
        return jsonify({"success": False, "message": "A reason is required for rejection or requested changes."}), 400

    with get_connection() as connection:
        with connection.cursor() as cursor:
            if user[3] != "tenant_admin":
                cursor.execute(
                    "SELECT created_by FROM content_drafts WHERE id=%s AND tenant_id=%s",
                    (draft_id, user[5]),
                )
                owner = cursor.fetchone()
                if not owner:
                    return jsonify({"success": False, "message": "Draft not found."}), 404
                if owner[0] == user[0]:
                    return jsonify({
                        "success": False,
                        "message": "You cannot approve your own content.",
                    }), 403
            cursor.execute("""
                UPDATE content_drafts
                SET status = %s,
                    rejection_reason = %s,
                    reviewed_by = %s,
                    reviewed_at = NOW(),
                    approved_by = CASE WHEN %s='approved' THEN %s ELSE approved_by END,
                    approved_at = CASE WHEN %s='approved' THEN NOW() ELSE approved_at END,
                    changes_requested = CASE WHEN %s='changes_requested' THEN %s ELSE NULL END,
                    updated_at = NOW()
                WHERE id = %s AND tenant_id = %s AND status = 'pending_approval'
                RETURNING id
            """, (
                {"approved": "approved", "rejected": "rejected", "changes_requested": "draft"}[decision],
                reason if decision in ("rejected", "changes_requested") else None,
                user[0],
                decision, user[0],
                decision,
                decision, reason,
                draft_id,
                user[5]
            ))
            draft = cursor.fetchone()
            if not draft:
                return jsonify({"success": False, "message": "Draft is not awaiting approval."}), 409
            cursor.execute("""
                SELECT id, platforms, scheduled_at, created_by, title, content
                FROM content_drafts WHERE id=%s AND tenant_id=%s
            """, (draft_id, user[5]))
            draft_row = cursor.fetchone()
            platforms = draft_row[1] if draft_row and isinstance(draft_row[1], list) else []
            scheduled_at = draft_row[2]
            creator_id = draft_row[3]
            draft_title = draft_row[4]
            draft_content = draft_row[5]
            cursor.execute("""
                SELECT asset_id FROM content_draft_media
                WHERE draft_id=%s AND tenant_id=%s
                ORDER BY asset_id
            """, (draft_id, user[5]))
            media_ids = [row[0] for row in cursor.fetchall()]
            approval_status = {
                "approved": "APPROVED",
                "rejected": "REJECTED",
                "changes_requested": "CHANGES_REQUESTED",
            }[decision]
            cursor.execute("""
                UPDATE content_approval_requests
                SET status=%s, decided_by=%s, decided_at=NOW(), decision_reason=%s
                WHERE tenant_id=%s AND draft_id=%s
                RETURNING id
            """, (approval_status, user[0], reason or None, user[5], draft_id))
            approval = cursor.fetchone()
            if approval:
                cursor.execute("""
                    INSERT INTO content_approval_decisions
                        (tenant_id, approval_request_id, draft_id, actor_user_id, decision, reason)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """, (user[5], approval[0], draft_id, user[0], approval_status, reason or None))
            if decision == "approved":
                if scheduled_at and scheduled_at > datetime.now(timezone.utc):
                    cursor.execute("""
                        UPDATE scheduled_posts
                        SET status='scheduled', updated_at=NOW()
                        WHERE draft_id=%s AND tenant_id=%s AND status='pending_approval'
                    """, (draft_id, user[5]))
            else:
                cursor.execute("""
                    UPDATE scheduled_posts
                    SET status='cancelled', updated_at=NOW()
                    WHERE draft_id=%s AND tenant_id=%s
                      AND status IN ('pending_approval', 'scheduled')
                """, (draft_id, user[5]))
            cursor.execute("""
                INSERT INTO audit_logs (tenant_id, actor_user_id, actor_role, action, resource_type, resource_id, description)
                VALUES (%s, %s, %s, %s, 'content_draft', %s, %s)
            """, (user[5], user[0], user[3], f"content.{decision}", str(draft_id), f"Draft {decision}"))
            created_jobs = []
            final_status = decision
            if decision == "approved":
                created_jobs, final_status = publish_draft_platforms(
                    cursor=cursor,
                    tenant_id=user[5],
                    actor_user_id=user[0],
                    draft_id=draft_id,
                    title=draft_title,
                    content=draft_content,
                    media_ids=media_ids,
                    platforms=platforms,
                    scheduled_at=scheduled_at,
                )
                cursor.execute("""
                    UPDATE content_drafts SET status=%s, updated_at=NOW()
                    WHERE id=%s AND tenant_id=%s
                """, (final_status, draft_id, user[5]))
            elif decision == "rejected":
                final_status = "rejected"
            else:
                final_status = "draft"

            notification_title = {
                "approved": "Content approved",
                "rejected": "Content rejected",
                "changes_requested": "Changes requested",
            }[decision]
            if decision == "approved" and final_status == "scheduled":
                notification_message = f"Draft #{draft_id} was approved and scheduled for publishing."
            elif decision == "approved":
                parts = []
                for job in created_jobs:
                    if job.get("status") == "PUBLISHED":
                        parts.append(f"{job['platform']}: published")
                    else:
                        detail = job.get("error") or "publishing failed"
                        parts.append(f"{job['platform']}: failed ({detail[:160]})")
                notification_message = "Content approval results — " + "; ".join(parts)
            else:
                notification_message = reason or f"Draft #{draft_id} was {decision.replace('_', ' ')}."
            cursor.execute("""
                INSERT INTO notifications
                    (tenant_id, user_id, title, message, category)
                VALUES (%s, %s, %s, %s, 'content')
            """, (user[5], creator_id, notification_title, notification_message))
    socketio.emit(
        "content_approval_decided",
        {"tenant_id": user[5], "draft_id": draft_id, "decision": decision,
         "final_status": final_status, "publishing_jobs": created_jobs},
        room=f"tenant:{user[5]}",
    )
    return jsonify({
        "success": True,
        "status": final_status,
        "approval_status": approval_status,
        "publishing_jobs": created_jobs,
    })


@app.route("/api/calendar/posts", methods=["GET"])
def list_calendar_posts():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] == "super_admin":
        return jsonify({"success": True, "posts": []})

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT id, title, platform, content, scheduled_at, status, draft_id
                FROM scheduled_posts
                WHERE tenant_id = %s AND status IN ('scheduled','published','failed')
                ORDER BY scheduled_at ASC
            """, (user[5],))
            rows = cursor.fetchall()

    return jsonify({"success": True, "posts": [{
        "id": row[0], "title": row[1], "platform": row[2],
        "content": row[3],
        "scheduled_at": row[4].isoformat(),
        "status": row[5], "draft_id": row[6]
    } for row in rows]})


@app.route("/api/calendar/posts", methods=["POST"])
def create_calendar_post():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] == "super_admin":
        return jsonify({"success": False, "message": "A tenant workspace is required."}), 400

    data = get_request_data()
    title = str(data.get("title") or "").strip()[:200]
    platform = str(data.get("platform") or "general").strip().lower()[:30]
    scheduled_at = str(data.get("scheduled_at") or "").strip()
    content = str(data.get("content") or "").strip() or None
    if not title or not scheduled_at:
        return jsonify({"success": False, "message": "Title and scheduled time are required."}), 400

    try:
        scheduled = datetime.fromisoformat(scheduled_at.replace("Z", "+00:00"))
        if scheduled.tzinfo is None:
            scheduled = scheduled.replace(tzinfo=timezone.utc)
    except ValueError:
        return jsonify({"success": False, "message": "Invalid scheduled time."}), 400

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                INSERT INTO scheduled_posts
                    (tenant_id, created_by, title, platform, content, scheduled_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id, status
            """, (user[5], user[0], title, platform, content, scheduled))
            row = cursor.fetchone()

    return jsonify({"success": True, "post": {"id": row[0], "status": row[1]}}), 201


@app.route("/api/calendar/posts/<int:post_id>/publish", methods=["POST"])
def publish_calendar_post(post_id):
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] not in {"tenant_admin", "employee"}:
        return jsonify({"success": False, "message": "A company member can publish a calendar post."}), 403
    if user[3] == "employee":
        with get_connection() as connection:
            with connection.cursor() as cursor:
                permission = load_employee_content_permission(cursor, user[5], user[0])
        if not permission:
            return jsonify({"success": False, "message": "An active employee account was not found."}), 403
        if permission[5]:
            return jsonify({
                "success": False,
                "message": "Approval is required for this employee. Submit the post through Content Studio for approval.",
            }), 403
        if not permission[4]:
            return jsonify({
                "success": False,
                "message": "You do not have permission to publish content. Ask your company administrator.",
            }), 403
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT title, platform, content, status, draft_id
                FROM scheduled_posts
                WHERE id=%s AND tenant_id=%s
                  AND (%s='tenant_admin' OR created_by=%s)
                FOR UPDATE
            """, (post_id, user[5], user[3], user[0]))
            post = cursor.fetchone()
            if not post:
                return jsonify({"success": False, "message": "Calendar post not found."}), 404
            if post[3] == "published":
                return jsonify({"success": False, "message": "This post was already published."}), 409
            title, platform, content, _status, draft_id = post
            media_ids = []
            if draft_id:
                cursor.execute("""
                    SELECT asset_id FROM content_draft_media
                    WHERE draft_id=%s AND tenant_id=%s
                    ORDER BY asset_id
                """, (draft_id, user[5]))
                media_ids = [row[0] for row in cursor.fetchall()]

            provider_post_id = None
            provider_error = None
            try:
                fernet = integration_fernet()
                target_platform = platform.lower().strip()
                if target_platform == "facebook":
                    provider_post_id = publish_to_facebook(
                        cursor=cursor,
                        tenant_id=user[5],
                        message=content or title,
                        media_ids=media_ids,
                        fernet=fernet,
                        upload_dir=UPLOAD_DIR,
                        api_json_fn=integration_api_json,
                        api_upload_fn=integration_api_upload_file,
                    )
                elif target_platform == "instagram":
                    provider_post_id = publish_to_instagram(
                        cursor=cursor,
                        tenant_id=user[5],
                        user_id=user[0],
                        caption=content or title,
                        media_ids=media_ids,
                        fernet=fernet,
                        secret_key=str(app.secret_key),
                        upload_dir=UPLOAD_DIR,
                        api_json_fn=integration_api_json,
                    )
                else:
                    provider_error = f"{platform} direct publishing is not configured."
            except Exception as exc:
                provider_error = str(exc)[:2000]
            if provider_post_id:
                cursor.execute("""
                    UPDATE scheduled_posts
                    SET status='published', published_at=NOW(), external_post_id=%s,
                        error_message=NULL, updated_at=NOW()
                    WHERE id=%s AND tenant_id=%s
                """, (provider_post_id, post_id, user[5]))
            else:
                cursor.execute("""
                    UPDATE scheduled_posts
                    SET status='failed', error_message=%s, updated_at=NOW()
                    WHERE id=%s AND tenant_id=%s
                """, (provider_error or "Publishing failed.", post_id, user[5]))
            cursor.execute("""
                INSERT INTO audit_logs
                    (tenant_id, actor_user_id, actor_role, action, resource_type, resource_id, description)
                VALUES (%s, %s, %s, %s, 'scheduled_post', %s, %s)
            """, (
                user[5], user[0], user[3],
                "social.publish_succeeded" if provider_post_id else "social.publish_failed",
                str(post_id),
                "Published from calendar" if provider_post_id else provider_error,
            ))
    if provider_post_id:
        return jsonify({"success": True, "provider_post_id": provider_post_id, "status": "published"}), 200
    return jsonify({"success": False, "message": provider_error or "Publishing failed.", "status": "failed"}), 502


@app.route("/api/calendar/posts/<int:post_id>", methods=["DELETE"])
def delete_calendar_post(post_id):
    user, error = require_active_workspace()
    if error:
        return error
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                DELETE FROM scheduled_posts
                WHERE id = %s AND tenant_id = %s AND status != 'published'
                  AND (%s = 'tenant_admin' OR created_by = %s)
                RETURNING id
            """, (post_id, user[5], user[3], user[0]))
            if not cursor.fetchone():
                return jsonify({"success": False, "message": "Post not found or already published."}), 404
    return jsonify({"success": True})


# ==================================================
# DASHBOARD, SOCIAL STATUS, AND NOTIFICATIONS
# ==================================================

def integration_fernet():
    try:
        from cryptography.fernet import Fernet
    except ImportError as exc:
        raise RuntimeError("Install project dependencies with pip install -r requirements.txt to enable encrypted provider connections.") from exc
    key = os.getenv("INTEGRATION_TOKEN_ENCRYPTION_KEY", "").strip()
    if not key:
        raise RuntimeError("Set INTEGRATION_TOKEN_ENCRYPTION_KEY in backend/.env before connecting provider accounts.")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise RuntimeError("INTEGRATION_TOKEN_ENCRYPTION_KEY must be a valid Fernet key.") from exc


def integration_api_json(url, *, params=None, form=None, bearer=None, multipart=False):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    boundary = None
    if form is None:
        body = None
    elif multipart:
        boundary = "----AI-Business-OS-" + secrets.token_hex(16)
        parts = []
        for name, value in form.items():
            parts.extend([
                f"--{boundary}\r\n".encode(),
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
                str(value).encode(), b"\r\n",
            ])
        parts.append(f"--{boundary}--\r\n".encode())
        body = b"".join(parts)
    else:
        body = urllib.parse.urlencode(form).encode()
    headers = {"Accept": "application/json"}
    if form is not None:
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}" if multipart else "application/x-www-form-urlencoded"
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST" if body else "GET")
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            error_data = json.loads(exc.read(4096).decode("utf-8", "replace"))
        except (ValueError, TypeError):
            error_data = {}
        provider_error = error_data.get("error", {}) if isinstance(error_data, dict) else {}
        if not isinstance(provider_error, dict):
            provider_error = {}
        error_code = provider_error.get("code", error_data.get("error_code") if isinstance(error_data, dict) else None)
        error_subcode = provider_error.get("error_subcode")
        user_msg = str(provider_error.get("error_user_msg") or provider_error.get("message") or "").strip()
        app.logger.warning("Provider API returned HTTP %s (code=%s, subcode=%s)", exc.code, error_code, error_subcode)
        code_str = str(error_code or "")
        if exc.code == 429 or code_str in {"4", "17", "32", "613"}:
            raise IntegrationError("RATE_LIMITED", "The platform API rate limit was reached. Wait a few minutes and try again.") from exc
        if code_str == "190":
            raise IntegrationError("TOKEN_EXPIRED", "The platform access token has expired or been revoked. Reconnect the account.") from exc
        if code_str in {"10", "200"} or (code_str.isdigit() and 200 <= int(code_str) <= 299):
            raise IntegrationError("MISSING_SCOPE", f"Permission denied by the provider ({user_msg or 'check granted OAuth scopes'}).") from exc
        if code_str in {"9004", "36000", "36001", "36002", "36003", "36004", "36005"}:
            raise IntegrationError("UNSUPPORTED_MEDIA", user_msg or "The provider rejected the media format or dimensions.") from exc
        raise IntegrationError("PROVIDER_ERROR", user_msg or "The provider rejected the request. Check the app settings and requested permissions.") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        app.logger.warning("Provider API connection failed (%s)", type(exc).__name__)
        raise IntegrationError("PROVIDER_UNREACHABLE", "The provider could not be reached. Try again shortly.") from None
    if not isinstance(result, dict):
        raise IntegrationError("PROVIDER_ERROR", "The provider returned an invalid response.")
    if result.get("error") or result.get("error_type") or result.get("error_message"):
        error_data = result.get("error")
        error_code = error_data.get("code") if isinstance(error_data, dict) else result.get("error_type", "provider_error")
        user_msg = str(error_data.get("error_user_msg") or error_data.get("message") or result.get("error_message") or "").strip() if isinstance(error_data, dict) else str(result.get("error_message") or "").strip()
        app.logger.warning("Provider API returned an error response (code=%s)", error_code)
        if isinstance(error_data, dict) and str(error_data.get("code")) == "190":
            raise IntegrationError("TOKEN_EXPIRED", "The platform access token has expired or been revoked. Reconnect the account.")
        if isinstance(error_data, dict) and str(error_data.get("code")) in {"4", "17", "32", "613"}:
            raise IntegrationError("RATE_LIMITED", "The platform API rate limit was reached. Wait a few minutes and try again.")
        raise IntegrationError("PROVIDER_ERROR", user_msg or "The provider rejected the request. Check app permissions and account access.")
    return result



def integration_api_upload_file(url, *, form, filename, file_bytes, mime_type, bearer):
    """Send a binary file to a provider using multipart/form-data."""
    boundary = "----AI-Business-OS-" + secrets.token_hex(16)
    parts = []

    for name, value in form.items():
        parts.extend([
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
            str(value).encode("utf-8"), b"\r\n",
        ])

    safe_filename = Path(filename).name.replace('"', "")
    parts.extend([
        f"--{boundary}\r\n".encode(),
        (
            f'Content-Disposition: form-data; name="source"; '
            f'filename="{safe_filename}"\r\n'
        ).encode(),
        f"Content-Type: {mime_type}\r\n\r\n".encode(),
        file_bytes,
        b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ])

    request = urllib.request.Request(
        url,
        data=b"".join(parts),
        headers={
            "Accept": "application/json",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Authorization": f"Bearer {bearer}",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            data = json.loads(exc.read(8192).decode("utf-8", "replace"))
            message = data.get("error", {}).get("message", "")
        except (ValueError, AttributeError):
            message = ""
        app.logger.warning("Facebook media upload failed: HTTP %s", exc.code)
        raise RuntimeError(
            f"Facebook rejected the media upload: {message or 'HTTP ' + str(exc.code)}"
        ) from None
    except (urllib.error.URLError, TimeoutError):
        raise RuntimeError("Could not reach Facebook while uploading media.") from None

    if not isinstance(result, dict) or result.get("error"):
        error = result.get("error", {}) if isinstance(result, dict) else {}
        message = error.get("message", "Invalid Facebook response.")
        raise RuntimeError(f"Facebook media upload failed: {message}")

    return result


def require_integration_admin():
    user, error = require_active_workspace()
    if error:
        return None, error
    if user[3] != "tenant_admin" or not user[5]:
        return None, (jsonify({"success": False, "message": "Only a company administrator can manage integrations."}), 403)
    try:
        integration_fernet()
    except RuntimeError as exc:
        return None, (jsonify({"success": False, "message": str(exc)}), 503)
    return user, None


def begin_provider_oauth(provider, user):
    state = secrets.token_urlsafe(32)
    session[f"oauth_{provider}"] = {
        "state": state, "tenant_id": user[5], "user_id": user[0],
        "created": int(datetime.now(timezone.utc).timestamp()),
    }
    if provider == "google":
        client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
        redirect_uri = os.getenv("GOOGLE_REDIRECT_URI", "").strip()
        if not client_id or not os.getenv("GOOGLE_CLIENT_SECRET", "").strip() or not redirect_uri:
            raise RuntimeError("Set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, and GOOGLE_REDIRECT_URI in backend/.env.")
        params = {
            "client_id": client_id, "redirect_uri": redirect_uri,
            "response_type": "code", "scope": "openid email https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.modify",
            "access_type": "offline", "prompt": "consent", "include_granted_scopes": "true", "state": state,
        }
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params)

    if provider == "tiktok":
        client_key = os.getenv("TIKTOK_CLIENT_KEY", "").strip()
        redirect_uri = os.getenv("TIKTOK_REDIRECT_URI", "").strip()
        if not client_key or not os.getenv("TIKTOK_CLIENT_SECRET", "").strip() or not redirect_uri:
            raise RuntimeError("Set TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET, and TIKTOK_REDIRECT_URI in backend/.env.")
        params = {"client_key": client_key, "redirect_uri": redirect_uri, "response_type": "code",
                  "scope": os.getenv("TIKTOK_OAUTH_SCOPES", "user.info.basic,video.publish").strip(), "state": state}
        return "https://www.tiktok.com/v2/auth/authorize/?" + urllib.parse.urlencode(params)

    if provider == "instagram":
        client_id = os.getenv("INSTAGRAM_APP_ID", "").strip()
        client_secret = os.getenv("INSTAGRAM_APP_SECRET", "").strip()
        redirect_uri = os.getenv("INSTAGRAM_REDIRECT_URI", "").strip()
        if not client_id or not client_secret or not redirect_uri:
            raise RuntimeError("Set INSTAGRAM_APP_ID, INSTAGRAM_APP_SECRET, and INSTAGRAM_REDIRECT_URI in backend/.env.")
        ig_scopes = normalize_scopes(
            os.getenv("INSTAGRAM_OAUTH_SCOPES", "instagram_business_basic,instagram_business_content_publish")
        )
        if "instagram_business_basic" not in ig_scopes:
            ig_scopes.insert(0, "instagram_business_basic")
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": ",".join(ig_scopes),
            "state": state,
            "enable_fb_login": "false",
        }
        return "https://www.instagram.com/oauth/authorize?" + urllib.parse.urlencode(params)

    client_id = os.getenv("META_APP_ID", "").strip()
    redirect_uri = os.getenv("META_REDIRECT_URI", "").strip()
    if not client_id or not os.getenv("META_APP_SECRET", "").strip() or not redirect_uri:
        raise RuntimeError("Set META_APP_ID, META_APP_SECRET, and META_REDIRECT_URI in backend/.env.")
    version = os.getenv("META_GRAPH_VERSION", "v27.0").strip()
    facebook_scope_allowlist = {"pages_show_list"}
    configured_scopes = os.getenv("META_OAUTH_SCOPES", "pages_show_list")
    scopes = []
    for scope in re.split(r"[ ,]+", configured_scopes.strip()):
        if scope in facebook_scope_allowlist and scope not in scopes:
            scopes.append(scope)
    if not scopes:
        raise RuntimeError("META_OAUTH_SCOPES must include pages_show_list to enumerate Facebook Pages.")
    params = {
        "client_id": client_id, "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": ",".join(scopes),
        "state": state,
    }
    return f"https://www.facebook.com/{version}/dialog/oauth?" + urllib.parse.urlencode(params)


def complete_oauth_state(provider):
    session_key = f"oauth_{provider}"
    pending = session.get(session_key)
    state = request.args.get("state", "")
    if not pending or not state or not hmac.compare_digest(str(pending.get("state", "")), state):
        raise ValueError("OAuth state validation failed. Restart the connection from the dashboard.")
    age = int(datetime.now(timezone.utc).timestamp()) - int(pending.get("created", 0))
    if age > 600:
        session.pop(session_key, None)
        raise ValueError("The connection request expired. Try connecting again.")
    user = get_authenticated_user()
    if not user or user[0] != pending.get("user_id") or user[5] != pending.get("tenant_id") or user[3] != "tenant_admin":
        raise ValueError("Your admin session changed during authorization. Sign in and retry.")
    session.pop(session_key, None)
    return pending


def _write_provider_connection(cursor, tenant_id, provider, account_id, account_name, credentials, metadata, user_id, expires_at):
    encrypted = integration_fernet().encrypt(json.dumps(credentials).encode()).decode()
    cursor.execute("""
        INSERT INTO provider_connections
            (tenant_id, provider, external_account_id, account_name, credentials_ciphertext, metadata, connected_by, expires_at)
        VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s)
        ON CONFLICT (tenant_id, provider, external_account_id) DO UPDATE SET
            account_name = EXCLUDED.account_name,
            credentials_ciphertext = EXCLUDED.credentials_ciphertext,
            metadata = EXCLUDED.metadata,
            connected_by = EXCLUDED.connected_by,
            expires_at = EXCLUDED.expires_at,
            updated_at = NOW()
    """, (tenant_id, provider, str(account_id), account_name, encrypted, json.dumps(metadata), user_id, expires_at))
    social_rows = []
    if provider == "meta":
        social_rows.append(("facebook", str(account_id), account_name))
    elif provider == "instagram":
        social_rows.append(("instagram", str(account_id), account_name))
    elif provider == "tiktok":
        social_rows.append((provider, str(account_id), account_name))
    for platform, external_id, display_name in social_rows:
        cursor.execute("""
            INSERT INTO social_accounts (tenant_id, platform, account_name, status, external_account_id)
            VALUES (%s, %s, %s, 'connected', %s)
            ON CONFLICT (tenant_id, platform, external_account_id) DO UPDATE
            SET account_name=EXCLUDED.account_name, status='connected', updated_at=NOW()
        """, (tenant_id, platform, display_name, external_id))


def store_provider_connection(tenant_id, provider, account_id, account_name, credentials, metadata, user_id, expires_at=None):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            _write_provider_connection(cursor, tenant_id, provider, account_id, account_name, credentials, metadata, user_id, expires_at)


def store_provider_connections(records):
    """Save a provider's multi-account result atomically."""
    with get_connection() as connection:
        with connection.cursor() as cursor:
            for record in records:
                _write_provider_connection(cursor, *record)


def provider_result_redirect(provider, result, reason=None):
    query = {"provider": provider, "connection": result}
    if reason:
        query["reason"] = str(reason)[:80]
    return redirect("/app?" + urllib.parse.urlencode(query) + "#integrations")


def provider_oauth_error_result():
    """Normalize Meta's OAuth errors; error callbacks never create connections."""
    error_code = (request.args.get("error") or request.args.get("error_code") or "").strip()
    description = (request.args.get("error_description") or request.args.get("error_message") or "").strip().lower()
    if not error_code and not description:
        return None
    if error_code == "access_denied" or request.args.get("error_reason") == "user_denied":
        return "cancelled", None
    if error_code == "100" or "invalid scope" in description or "invalid scopes" in description:
        return "error", "invalid_scope"
    safe_code = re.sub(r"[^a-zA-Z0-9_-]", "", error_code)[:60]
    return "error", safe_code or "provider_error"


def oauth_failure_reason(exc):
    message = str(exc).lower()
    if "token has expired" in message or "expired token" in message:
        return "token_expired"
    if "state" in message or "admin session" in message or "request expired" in message:
        return "oauth_state"
    if "pages_show_list" in message:
        return "missing_pages_permission"
    if "no pages" in message:
        return "no_pages"
    if "page credentials" in message:
        return "page_credentials"
    if "access token" in message or "authorization code" in message:
        return "token_exchange"
    if "permission" in message or "rejected" in message:
        return "permissions"
    return "provider_error"


@app.route("/api/integrations", methods=["GET"])
def list_integrations():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] == "super_admin":
        return jsonify({"success": True, "integrations": []})
    now = datetime.now(timezone.utc)
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT provider, external_account_id, account_name, metadata, updated_at, expires_at
                FROM provider_connections WHERE tenant_id = %s
                ORDER BY provider, updated_at DESC, account_name
            """, (user[5],))
            rows = cursor.fetchall()
    return jsonify({"success": True, "integrations": [{
        "provider": row[0],
        "account_id": row[1],
        "account_name": row[2],
        "metadata": row[3] or {},
        "connected_at": row[4].isoformat(),
        "expires_at": row[5].isoformat() if row[5] else None,
        "expired": bool(row[5] and row[5] <= now),
        "scopes": normalize_scopes((row[3] or {}).get("scopes")),
    } for row in rows]})


@app.route("/api/integrations/instagram/account", methods=["GET"])
def instagram_account_info():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] == "super_admin" or not user[5]:
        return jsonify({"success": False, "message": "A company workspace is required."}), 400
    try:
        fernet = integration_fernet()
        with get_connection() as connection:
            with connection.cursor() as cursor:
                ig_id, access_token, meta = ensure_instagram_connection_valid(
                    cursor, user[5], fernet, integration_api_json, require_publish_scope=False
                )
        version = os.getenv("INSTAGRAM_GRAPH_VERSION", "v27.0").strip()
        profile_response = integration_api_json(
            f"https://graph.instagram.com/{version}/me",
            params={
                "fields": "user_id,username,account_type,name,profile_picture_url",
                "access_token": access_token,
            },
        )
        profile_data = profile_response.get("data")
        profile = profile_data[0] if isinstance(profile_data, list) and profile_data else profile_response
        return jsonify({
            "success": True,
            "account": {
                "instagram_id": str(profile.get("user_id") or ig_id),
                "username": profile.get("username") or meta.get("username"),
                "name": profile.get("name") or meta.get("name") or "",
                "account_type": profile.get("account_type") or meta.get("account_type") or "BUSINESS",
                "profile_picture_url": profile.get("profile_picture_url") or meta.get("profile_picture_url") or "",
                "scopes": meta.get("scopes", []),
                "can_publish": "instagram_business_content_publish" in meta.get("scopes", []),
            },
        })
    except IntegrationError as exc:
        return jsonify({"success": False, "error_code": exc.code, "message": exc.message}), 422
    except Exception:
        app.logger.warning("Instagram account info retrieval failed")
        return jsonify({"success": False, "message": "Could not retrieve Instagram account details."}), 502


@app.route("/api/integrations/instagram/refresh", methods=["POST"])
def refresh_instagram_token_route():
    user, error = require_integration_admin()
    if error:
        return error
    try:
        fernet = integration_fernet()
        with get_connection() as connection:
            with connection.cursor() as cursor:
                ig_id, access_token, _meta = ensure_instagram_connection_valid(
                    cursor, user[5], fernet, integration_api_json, require_publish_scope=False
                )
                new_token, expires_in = refresh_instagram_long_lived_token(access_token, integration_api_json)
                now = datetime.now(timezone.utc)
                new_expires = now + timedelta(seconds=expires_in) if expires_in else None
                encrypted = fernet.encrypt(json.dumps({"access_token": new_token, "token_type": "bearer"}).encode()).decode()
                cursor.execute("""
                    UPDATE provider_connections
                    SET credentials_ciphertext=%s, expires_at=%s, updated_at=NOW()
                    WHERE tenant_id=%s AND provider='instagram' AND external_account_id=%s
                """, (encrypted, new_expires, user[5], ig_id))
                cursor.execute("""
                    UPDATE social_accounts SET status='connected', updated_at=NOW()
                    WHERE tenant_id=%s AND platform='instagram' AND external_account_id=%s
                """, (user[5], ig_id))
        return jsonify({"success": True, "expires_at": new_expires.isoformat() if new_expires else None})
    except IntegrationError as exc:
        return jsonify({"success": False, "error_code": exc.code, "message": exc.message}), 422
    except Exception:
        app.logger.warning("Instagram manual token refresh failed")
        return jsonify({"success": False, "message": "Unable to refresh Instagram token. Reconnect Instagram."}), 502


@app.route("/api/integrations/<provider>/connect", methods=["GET"])
def connect_provider(provider):
    if provider not in {"google", "meta", "instagram", "tiktok"}:
        return jsonify({"success": False, "message": "Unsupported provider."}), 404
    user, error = require_integration_admin()
    if error:
        return error
    redirect_env = {
        "google": "GOOGLE_REDIRECT_URI", "meta": "META_REDIRECT_URI",
        "instagram": "INSTAGRAM_REDIRECT_URI", "tiktok": "TIKTOK_REDIRECT_URI",
    }[provider]
    callback = urllib.parse.urlparse(os.getenv(redirect_env, "").strip())
    expected_callback_path = f"/api/integrations/{provider}/callback"
    if not callback.scheme or not callback.netloc:
        return provider_result_redirect(provider, "error", "redirect_uri_mismatch")
    if provider in {"meta", "instagram", "tiktok"} and callback.scheme != "https":
        return provider_result_redirect(provider, "error", "redirect_uri_mismatch")
    if callback.path and callback.path != expected_callback_path:
        return provider_result_redirect(provider, "error", "redirect_uri_mismatch")
    if callback.scheme in {"http", "https"} and callback.netloc and request.host.lower() != callback.netloc.lower():
        return provider_result_redirect(provider, "error", "origin_mismatch")
    try:
        return redirect(begin_provider_oauth(provider, user))
    except RuntimeError as exc:
        return jsonify({"success": False, "message": str(exc)}), 503


@app.route("/api/integrations/meta/token", methods=["POST"])
def connect_meta_with_token():
    """Accept a Meta user token over the authenticated HTTPS app and encrypt it at rest."""
    user, error = require_integration_admin()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    token = data.get("access_token")
    if not isinstance(token, str) or not 40 <= len(token.strip()) <= 10000:
        return jsonify({"success": False, "message": "Paste a valid Meta user access token."}), 400
    token = token.strip()
    version = os.getenv("META_GRAPH_VERSION", "v27.0").strip()
    base = f"https://graph.facebook.com/{version}"
    try:
        identity = integration_api_json(base + "/me", params={"fields": "id,name"}, bearer=token)
        user_token = token
        expires_in = 0
        app_id = os.getenv("META_APP_ID", "").strip()
        app_secret = os.getenv("META_APP_SECRET", "").strip()
        if app_id and app_secret:
            exchanged = integration_api_json(base + "/oauth/access_token", params={
                "grant_type": "fb_exchange_token", "client_id": app_id,
                "client_secret": app_secret, "fb_exchange_token": token,
            })
            user_token = exchanged.get("access_token", token)
            expires_in = int(exchanged.get("expires_in", 0))
        granted_permissions = integration_api_json(base + "/me/permissions", bearer=user_token).get("data", [])
        granted_names = {
            item.get("permission") for item in granted_permissions
            if item.get("status") == "granted"
        }
        if "pages_show_list" not in granted_names:
            return jsonify({
                "success": False,
                "message": "This token is valid, but it does not grant pages_show_list. Generate a fresh user token for this Meta app and grant pages_show_list, then retry.",
            }), 422
        pages = integration_api_json(base + "/me/accounts", params={
            "fields": "id,name,access_token", "limit": "100",
        }, bearer=user_token).get("data", [])
        records = []
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in) if expires_in else None
        for page in pages:
            page_id, page_name, page_token = page.get("id"), page.get("name"), page.get("access_token")
            if not page_id or not page_token:
                continue
            credentials = {"page_access_token": page_token, "user_access_token": user_token}
            metadata = {"page_id": str(page_id)}
            records.append((user[5], "meta", page_id, page_name or page_id, credentials, metadata, user[0], expires_at))
        if not records:
            return jsonify({"success": False, "message": "Token was accepted, but no Pages were returned. Check pages_show_list permission and Page access."}), 422
        store_provider_connections(records)
        return jsonify({"success": True, "pages_connected": len(records), "meta_account": identity.get("name")}), 200
    except Exception as exc:
        app.logger.warning("Manual Meta token connection failed (%s)", type(exc).__name__)
        if "token has expired" in str(exc).lower() or "expired token" in str(exc).lower():
            return jsonify({"success": False, "message": "This Meta user access token has expired. Generate a fresh user token for the same Meta app, grant pages_show_list and Page access, then paste the new token here."}), 422
        return jsonify({"success": False, "message": "Meta rejected the token or required Page access. Generate a user token for the same Meta app with pages_show_list and access to at least one Facebook Page."}), 422


@app.route("/api/integrations/google/callback", methods=["GET"])
def google_oauth_callback():
    try:
        pending = complete_oauth_state("google")
        if request.args.get("error"):
            return provider_result_redirect("gmail", "cancelled")
        code = request.args.get("code", "")
        if not code:
            raise ValueError("Google did not return an authorization code.")
        token_data = integration_api_json("https://oauth2.googleapis.com/token", form={
            "code": code, "client_id": os.getenv("GOOGLE_CLIENT_ID", ""),
            "client_secret": os.getenv("GOOGLE_CLIENT_SECRET", ""),
            "redirect_uri": os.getenv("GOOGLE_REDIRECT_URI", ""), "grant_type": "authorization_code",
        })
        access_token = token_data.get("access_token")
        if not access_token:
            raise RuntimeError("Google did not issue an access token.")
        identity = integration_api_json("https://www.googleapis.com/oauth2/v2/userinfo", bearer=access_token)
        email = str(identity.get("email", "")).strip().lower()
        if not email:
            raise RuntimeError("Google did not return an account email.")
        credentials = {"access_token": access_token, "refresh_token": token_data.get("refresh_token"), "token_type": token_data.get("token_type", "Bearer")}
        if not credentials["refresh_token"]:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT credentials_ciphertext FROM provider_connections WHERE tenant_id=%s AND provider='google' AND external_account_id=%s", (pending["tenant_id"], email))
                    old = cursor.fetchone()
            if old:
                previous = json.loads(integration_fernet().decrypt(old[0].encode()).decode())
                credentials["refresh_token"] = previous.get("refresh_token")
        expires = datetime.now(timezone.utc) + timedelta(seconds=int(token_data.get("expires_in", 3600)))
        granted_scopes = token_data.get("scope") or (
            "openid email https://www.googleapis.com/auth/gmail.send "
            "https://www.googleapis.com/auth/gmail.readonly "
            "https://www.googleapis.com/auth/gmail.modify"
        )
        store_provider_connection(
            pending["tenant_id"], "google", email, email, credentials,
            {"scopes": granted_scopes, "email_verified": identity.get("verified_email") is True},
            pending["user_id"], expires,
        )
        return provider_result_redirect("gmail", "connected")
    except Exception as exc:
        app.logger.warning("Google OAuth callback failed (%s)", type(exc).__name__)
        return provider_result_redirect("gmail", "error")


class GmailDeliveryError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def user_can_compose_company_email(user):
    if user[3] == "tenant_admin":
        return True
    if user[3] != "employee" or not user[5]:
        return False
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""SELECT COALESCE(p.can_create, FALSE)
                FROM user_feature_permissions p
                JOIN platform_features f ON f.id=p.feature_id
                WHERE p.user_id=%s AND p.tenant_id=%s AND f.feature_key='gmail'""",
                (user[0], user[5]))
            row = cursor.fetchone()
    return bool(row and row[0])


def email_sender_identity(user):
    business_name = (user[7] or user[6] or "").strip()
    person = (user[1] or "").strip()
    if user[3] == "tenant_admin":
        identity = business_name or person
        return identity, identity
    position = _email_sender_job_title(user)
    if user[3] == "employee":
        signature_lines = [person, position, business_name]
        signature = "\n".join(line for line in signature_lines if line)
        identity = " · ".join(line for line in signature_lines if line)
        return identity, signature
    return person, person


def _email_sender_job_title(user):
    if user[3] != "employee" or not user[5]:
        return ""
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT position FROM employees WHERE tenant_id=%s AND user_id=%s AND status='active' LIMIT 1",
                (user[5], user[0]),
            )
            row = cursor.fetchone()
    return str(row[0]).strip() if row and row[0] else ""


def email_sender_details(user):
    sender_identity, _signature = email_sender_identity(user)
    company_name = (user[7] or user[6] or "").strip()
    job_title = _email_sender_job_title(user)
    person_name = (user[1] or "").strip()
    sender_name = company_name if user[3] == "tenant_admin" and company_name else person_name
    if user[3] == "tenant_admin":
        sender_role = "company administrator and employer"
    elif user[3] == "employee":
        sender_role = f"employee ({job_title})" if job_title else "employee"
    else:
        sender_role = str(user[3] or "account holder")
    sender_email = ""
    if user[5]:
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""SELECT external_account_id FROM provider_connections
                    WHERE tenant_id=%s AND provider='google' ORDER BY updated_at DESC LIMIT 1""",
                    (user[5],))
                row = cursor.fetchone()
        sender_email = str(row[0]).strip() if row and row[0] else ""
    sender_email = sender_email or str(user[2] or "").strip()
    return {
        "sender_identity": sender_identity,
        "sender_name": sender_name,
        "sender_email": sender_email,
        "sender_role": sender_role,
        "sender_job_title": job_title,
        "company_name": company_name,
    }


def with_business_email_signature(body, user):
    _sender_identity, signature = email_sender_identity(user)
    clean_body = (body or "").rstrip()
    if not signature:
        return clean_body
    signature_block = f"Best regards,\n{signature}"
    if clean_body.endswith(signature_block):
        return clean_body
    clean_body = re.sub(
        r"\n{1,2}(?:best regards|kind regards|regards|sincerely|thanks|thank you),?\s*(?:\n[^\n]*){0,4}\s*$",
        "",
        clean_body,
        flags=re.IGNORECASE,
    ).rstrip()
    if clean_body == signature or clean_body.endswith("\n" + signature):
        clean_body = clean_body[:-len(signature)].rstrip()
    return f"{clean_body}\n\n{signature_block}" if clean_body else signature_block


def gmail_credentials_for_user(user):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""SELECT external_account_id, credentials_ciphertext, metadata FROM provider_connections
                WHERE tenant_id=%s AND provider='google' ORDER BY updated_at DESC LIMIT 1""", (user[5],))
            row = cursor.fetchone()
    if not row:
        raise GmailDeliveryError("GMAIL_NOT_CONNECTED", "Gmail is not connected. Connect a company Gmail account first.")
    if "gmail.send" not in _normalized_gmail_scopes(row[2]):
        raise GmailDeliveryError(
            "GMAIL_SCOPE_MISSING",
            "The connected account is missing the Gmail sending permission (gmail.send). Reconnect Gmail and approve this permission.",
        )
    try:
        credentials = json.loads(integration_fernet().decrypt(row[1].encode()).decode())
    except Exception:
        raise GmailDeliveryError("GMAIL_CREDENTIALS_UNREADABLE", "Saved Gmail credentials cannot be decrypted. Check the integration encryption key and reconnect Gmail if the key changed.") from None
    if not credentials.get("refresh_token"):
        raise GmailDeliveryError("GMAIL_REAUTH_REQUIRED", "Gmail authorization needs renewal. Disconnect and reconnect the account.")
    token_request = urllib.request.Request("https://oauth2.googleapis.com/token", data=urllib.parse.urlencode({
        "client_id": os.getenv("GOOGLE_CLIENT_ID", ""),
        "client_secret": os.getenv("GOOGLE_CLIENT_SECRET", ""),
        "refresh_token": credentials["refresh_token"], "grant_type": "refresh_token",
    }).encode(), headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST")
    try:
        with urllib.request.urlopen(token_request, timeout=20) as response:
            token_data = json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        try:
            error_data = json.loads(exc.read(4096).decode("utf-8", "replace"))
        except (ValueError, TypeError):
            error_data = {}
        error_code = error_data.get("error")
        if error_code == "invalid_grant":
            raise GmailDeliveryError("GMAIL_REAUTH_REQUIRED", "Gmail authorization expired or was revoked. Disconnect Gmail and connect it again.") from None
        if error_code == "invalid_client":
            raise GmailDeliveryError("GOOGLE_OAUTH_CONFIG", "Google OAuth client configuration is invalid. Check the server's Google client ID and secret.") from None
        raise GmailDeliveryError("GOOGLE_TOKEN_FAILED", "Google could not refresh Gmail access. Check OAuth configuration and reconnect the account.") from None
    except (urllib.error.URLError, TimeoutError):
        raise GmailDeliveryError("GOOGLE_UNREACHABLE", "Google authorization could not be reached. Check the server's network connection.") from None
    if not token_data.get("access_token"):
        raise GmailDeliveryError("GOOGLE_TOKEN_EMPTY", "Google did not return an access token. Reconnect Gmail.")
    return row[0], token_data["access_token"]


def _normalized_gmail_scopes(metadata):
    if isinstance(metadata, str):
        try:
            metadata = json.loads(metadata)
        except json.JSONDecodeError:
            metadata = {}
    if not isinstance(metadata, dict):
        return set()
    scopes = metadata.get("scopes", [])
    if isinstance(scopes, str):
        scopes = re.split(r"[\s,]+", scopes.strip())
    if not isinstance(scopes, (list, tuple, set)):
        return set()
    return {
        str(scope).strip().rstrip("/").rsplit("/", 1)[-1]
        for scope in scopes
        if str(scope).strip()
    }


MAX_BCC_EMPLOYEE_RECIPIENTS = 500


def normalize_employee_recipient_ids(value):
    if not isinstance(value, list):
        raise ValueError("Employee recipients must be a list of IDs.")
    if len(value) > MAX_BCC_EMPLOYEE_RECIPIENTS:
        raise ValueError(f"Select no more than {MAX_BCC_EMPLOYEE_RECIPIENTS} employees.")
    result = []
    for employee_id in value:
        if type(employee_id) is not int or employee_id <= 0:
            raise ValueError("One or more selected employee IDs are invalid.")
        if employee_id not in result:
            result.append(employee_id)
    return result


def stored_employee_recipient_ids(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise RuntimeError("Stored employee recipient IDs are invalid.") from exc
    if value is None:
        return []
    try:
        return normalize_employee_recipient_ids(value)
    except ValueError as exc:
        raise RuntimeError("Stored employee recipient IDs are invalid.") from exc


def resolve_employee_email_recipients(cursor, tenant_id, employee_ids):
    if not employee_ids:
        return []
    cursor.execute("""
        SELECT id, full_name, email
        FROM employees
        WHERE tenant_id=%s AND id=ANY(%s) AND status='active'
          AND email IS NOT NULL AND BTRIM(email)<>''
    """, (tenant_id, employee_ids))
    rows = cursor.fetchall()
    by_id = {row[0]: row for row in rows}
    if set(by_id) != set(employee_ids):
        raise ValueError("One or more selected employees are inactive or no longer have an email address.")

    recipients = []
    seen_emails = set()
    for employee_id in employee_ids:
        row = by_id[employee_id]
        email = str(row[2] or "").strip().lower()
        if len(email) > 254 or not valid_email(email):
            raise ValueError("One or more selected employees have an invalid email address.")
        if email not in seen_emails:
            recipients.append({"id": row[0], "name": row[1], "email": email})
            seen_emails.add(email)
    return recipients


def email_recipient_display(employee_ids, recipient_email):
    if employee_ids:
        count = len(employee_ids)
        return f"{count} employee{'s' if count != 1 else ''} (BCC)"
    return recipient_email or "recipient not set"


@app.route("/api/gmail/employee-recipients", methods=["GET"])
def gmail_employee_recipients():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] != "tenant_admin":
        return jsonify({"success": False, "message": "Only the company administrator can select employee recipients."}), 403
    if not user_can_compose_company_email(user):
        return jsonify({"success": False, "message": "The company administrator has not granted email compose permission."}), 403

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT id, full_name, email, department, position
                FROM employees
                WHERE tenant_id=%s AND status='active'
                  AND email IS NOT NULL AND BTRIM(email)<>''
                ORDER BY full_name, id
            """, (user[5],))
            rows = cursor.fetchall()

    employees = []
    for row in rows:
        email = str(row[2] or "").strip().lower()
        if valid_email(email) and len(email) <= 254:
            employees.append({
                "id": row[0],
                "name": row[1],
                "email": email,
                "department": row[3] or "",
                "position": row[4] or "",
            })
    return jsonify({"success": True, "employees": employees})


@app.route("/api/gmail/status", methods=["GET"])
def gmail_connection_status():
    user, error = require_active_workspace()
    if error:
        return error
    if not user_can_compose_company_email(user):
        return jsonify({"success": False, "message": "The company administrator has not granted you email compose permission."}), 403
    try:
        sender_email, _access_token = gmail_credentials_for_user(user)
        return jsonify({
            "success": True,
            "status": "connected",
            "sender_email": sender_email,
            "permissions": ["gmail.send"],
        })
    except GmailDeliveryError as exc:
        state = {
            "GMAIL_NOT_CONNECTED": "not_connected",
            "GMAIL_REAUTH_REQUIRED": "authorization_expired",
            "GMAIL_SCOPE_MISSING": "missing_permission",
        }.get(exc.code, "unavailable")
        return jsonify({
            "success": True,
            "status": state,
            "error_code": exc.code,
            "message": str(exc),
            "missing_permissions": ["gmail.send"] if state == "missing_permission" else [],
        })
    except Exception as exc:
        app.logger.warning("Gmail connection status check failed (%s)", type(exc).__name__)
        return jsonify({
            "success": False,
            "status": "unavailable",
            "message": "Could not verify the Gmail connection. Try again shortly.",
        }), 502


def gmail_api_request(access_token, path, payload=None):
    url = "https://gmail.googleapis.com/gmail/v1/users/me/" + path
    body = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=body, headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}, method="POST" if body else "GET")
    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        try:
            error_data = json.loads(exc.read(4096).decode("utf-8", "replace"))
        except (ValueError, TypeError):
            error_data = {}
        reason = ((error_data.get("error") or {}).get("errors") or [{}])[0].get("reason", "")
        if exc.code == 401:
            raise GmailDeliveryError("GMAIL_REAUTH_REQUIRED", "Gmail rejected the access token. Reconnect the account and grant the requested Gmail scopes.") from None
        if exc.code == 403 and reason in {"insufficientPermissions", "insufficientAuthenticationScopes"}:
            permission = "gmail.send" if path == "messages/send" else "gmail.readonly"
            raise GmailDeliveryError(
                "GMAIL_SCOPE_MISSING",
                f"Gmail denied this action because the {permission} permission is missing. Reconnect Gmail and approve this permission.",
            ) from None
        if exc.code == 403:
            raise GmailDeliveryError("GMAIL_API_FORBIDDEN", "Google denied this Gmail action. Confirm the Gmail API is enabled and this account is authorized.") from None
        if exc.code == 429:
            raise GmailDeliveryError("GMAIL_RATE_LIMITED", "Gmail is temporarily rate limited. Wait briefly, then try again.") from None
        raise GmailDeliveryError(f"GMAIL_HTTP_{exc.code}", f"Gmail did not accept the request (HTTP {exc.code}).") from None
    except (urllib.error.URLError, TimeoutError):
        raise GmailDeliveryError("GMAIL_UNREACHABLE", "Gmail could not be reached. Check the server's network connection and try again.") from None


def decode_gmail_body(payload):
    data = payload.get("body", {}).get("data")
    if data:
        raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
        return raw.decode("utf-8", "replace")
    for part in payload.get("parts", []):
        found = decode_gmail_body(part)
        if found and part.get("mimeType") == "text/plain":
            return found
    return ""


@app.route("/api/gmail/messages", methods=["GET"])
def gmail_list_messages():
    user, error = require_active_workspace()
    if error: return error
    if user[3] != "tenant_admin":
        return jsonify({"success": False, "message": "Only the company administrator can access the connected mailbox."}), 403
    try:
        _, token = gmail_credentials_for_user(user)
        listing = gmail_api_request(token, "messages?maxResults=25")
        messages = []
        with get_connection() as connection:
            with connection.cursor() as cursor:
                for item in listing.get("messages", []):
                    msg = gmail_api_request(token, f"messages/{urllib.parse.quote(item['id'])}?format=full")
                    headers = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
                    body = decode_gmail_body(msg.get("payload", {}))[:20000]
                    sender = headers.get("from", "")[:254]
                    recipient = headers.get("to", "")[:254]
                    subject = headers.get("subject", "")[:1000]
                    direction = "outbound" if "SENT" in msg.get("labelIds", []) else "inbound"
                    cursor.execute("""INSERT INTO gmail_message_records
                        (tenant_id, provider_message_id, thread_id, direction, sender_email, recipient_email, subject, body_text, message_date)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,TO_TIMESTAMP(%s::double precision/1000))
                        ON CONFLICT (tenant_id, provider_message_id) DO UPDATE SET subject=EXCLUDED.subject, body_text=EXCLUDED.body_text, synced_at=NOW()""",
                        (user[5], msg["id"], msg.get("threadId"), direction, sender, recipient, subject, body, int(msg.get("internalDate", 0))))
                    messages.append({"id": msg["id"], "thread_id": msg.get("threadId"), "direction": direction, "from": sender, "to": recipient, "subject": subject, "body": body, "date": msg.get("internalDate")})
        return jsonify({"success": True, "messages": messages})
    except GmailDeliveryError as exc:
        app.logger.warning("Gmail inbox load failed (%s)", exc.code)
        return jsonify({"success": False, "error_code": exc.code, "message": str(exc)}), 502
    except Exception as exc:
        app.logger.warning("Gmail inbox load failed (%s)", type(exc).__name__)
        return jsonify({"success": False, "message": "Could not load Gmail. Reconnect the account and grant Gmail read access."}), 502


@app.route("/api/gmail/reply", methods=["POST"])
def gmail_reply_message():
    user, error = require_active_workspace()
    if error: return error
    if user[3] != "tenant_admin":
        return jsonify({"success": False, "message": "Only the company administrator can reply from the connected mailbox."}), 403
    data = request.get_json(silent=True) or {}
    thread_id = str(data.get("thread_id") or "")[:255]
    to_address = str(data.get("to") or "").strip()
    subject = str(data.get("subject") or "").strip()[:1000]
    body = str(data.get("body") or "").strip()
    if not thread_id or not valid_email(to_address) or not subject or not body or len(body) > 20000:
        return jsonify({"success": False, "message": "A recipient, subject, thread, and reply body are required."}), 400
    try:
        sender, token = gmail_credentials_for_user(user)
        thread = gmail_api_request(token, f"threads/{urllib.parse.quote(thread_id)}?format=full")
        previous = (thread.get("messages") or [])[-1] if thread.get("messages") else {}
        previous_headers = {h["name"].lower(): h["value"] for h in previous.get("payload", {}).get("headers", [])}
        signed_body = with_business_email_signature(body, user)
        message = EmailMessage(); message["To"] = to_address
        message["Subject"] = previous_headers.get("subject", subject) if previous_headers.get("subject", subject).lower().startswith("re:") else "Re: " + previous_headers.get("subject", subject)
        if previous_headers.get("message-id"):
            message["In-Reply-To"] = previous_headers["message-id"]
            prior_references = previous_headers.get("references", "").strip()
            message["References"] = (prior_references + " " + previous_headers["message-id"]).strip()
        message.set_content(signed_body)
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode().rstrip("=")
        result = gmail_api_request(token, "messages/send", {"raw": raw, "threadId": thread_id})
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""INSERT INTO gmail_message_records
                    (tenant_id, provider_message_id, thread_id, direction, sender_email, recipient_email, subject, body_text, message_date)
                    VALUES (%s,%s,%s,'outbound',%s,%s,%s,%s,NOW()) ON CONFLICT DO NOTHING""",
                    (user[5], result["id"], thread_id, sender, to_address, message["Subject"], signed_body))
                sender_identity, _signature = email_sender_identity(user)
                cursor.execute("""INSERT INTO gmail_email_history
                    (tenant_id, created_by, sender_identity, sender_email, recipient_email, subject, body_text,
                     status, provider_message_id, sent_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,'SENT',%s,NOW())""",
                    (user[5], user[0], sender_identity, sender, to_address, message["Subject"], signed_body, result["id"]))
        return jsonify({"success": True, "message": "Reply sent and saved."})
    except GmailDeliveryError as exc:
        app.logger.warning("Gmail reply failed (%s)", exc.code)
        return jsonify({"success": False, "error_code": exc.code, "message": str(exc)}), 502
    except Exception as exc:
        app.logger.warning("Gmail reply failed (%s)", type(exc).__name__)
        return jsonify({"success": False, "message": "Could not send this reply. Confirm Gmail read and send access, then reconnect."}), 502


@app.route("/api/gmail/drafts", methods=["GET", "POST"])
def gmail_drafts():
    user, error = require_active_workspace()
    if error:
        return error
    if not user_can_compose_company_email(user):
        return jsonify({"success": False, "message": "The company administrator has not granted you email compose permission."}), 403
    if request.method == "GET":
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""SELECT id, recipient_email, subject, body_text, status, sender_identity,
                    sender_email, created_at, employee_recipient_ids
                    FROM gmail_email_history WHERE tenant_id=%s AND created_by=%s AND status='DRAFT'
                    ORDER BY updated_at DESC LIMIT 100""", (user[5], user[0]))
                rows = cursor.fetchall()
        return jsonify({"success": True, "drafts": [{
            "id": row[0], "to": row[1] or "",
            "employee_ids": stored_employee_recipient_ids(row[8]),
            "recipient_display": email_recipient_display(stored_employee_recipient_ids(row[8]), row[1]),
            "subject": row[2], "body": row[3],
            "status": row[4], "sender_identity": row[5], "sender_email": row[6],
            "created_at": row[7].isoformat()
        } for row in rows]})

    data = request.get_json(silent=True) or {}
    email_id = data.get("email_id")
    recipient = str(data.get("to") or "").strip()
    try:
        employee_ids = normalize_employee_recipient_ids(data.get("employee_ids", []))
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    if employee_ids and user[3] != "tenant_admin":
        return jsonify({"success": False, "message": "Only the company administrator can send to employee groups."}), 403
    if employee_ids and recipient:
        return jsonify({"success": False, "message": "Choose either one email address or selected employees, not both."}), 400
    subject = str(data.get("subject") or "").strip()
    body = str(data.get("body") or "").strip()
    if recipient and not valid_email(recipient):
        return jsonify({"success": False, "message": "Enter a valid recipient email address."}), 400
    if len(recipient) > 254 or len(subject) > 250 or len(body) > 20000 or not body:
        return jsonify({"success": False, "message": "Email fields exceed their limits or the message body is empty."}), 400
    sender_identity, _signature = email_sender_identity(user)
    sender_details = email_sender_details(user)
    with get_connection() as connection:
        with connection.cursor() as cursor:
            if employee_ids:
                try:
                    resolve_employee_email_recipients(cursor, user[5], employee_ids)
                except ValueError as exc:
                    return jsonify({"success": False, "message": str(exc)}), 400
            if email_id:
                try:
                    email_id = int(email_id)
                except (TypeError, ValueError):
                    return jsonify({"success": False, "message": "Invalid draft identifier."}), 400
                cursor.execute("""UPDATE gmail_email_history SET recipient_email=%s, subject=%s,
                    body_text=%s, sender_identity=%s, sender_email=%s,
                    employee_recipient_ids=%s::jsonb, bcc_recipient_emails='[]'::jsonb, status='DRAFT',
                    failure_code=NULL, updated_at=NOW()
                    WHERE id=%s AND tenant_id=%s AND created_by=%s AND status IN ('DRAFT','FAILED')
                    RETURNING id""", (recipient or None, subject, body, sender_identity,
                                       sender_details["sender_email"], json.dumps(employee_ids),
                                       email_id, user[5], user[0]))
                saved = cursor.fetchone()
                if not saved:
                    return jsonify({"success": False, "message": "Draft not found or it can no longer be edited."}), 404
                email_id = saved[0]
            else:
                cursor.execute("""INSERT INTO gmail_email_history
                    (tenant_id, created_by, sender_identity, sender_email, recipient_email, subject,
                     body_text, employee_recipient_ids, status)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,'DRAFT') RETURNING id""",
                    (user[5], user[0], sender_identity, sender_details["sender_email"],
                     recipient or None, subject, body, json.dumps(employee_ids)))
                email_id = cursor.fetchone()[0]
    return jsonify({
        "success": True, "email_id": email_id, "status": "DRAFT",
        "recipient_count": len(employee_ids), "message": "Email draft saved."
    })


@app.route("/api/gmail/drafts/<int:email_id>", methods=["GET"])
def gmail_get_draft(email_id):
    user, error = require_active_workspace()
    if error:
        return error
    if not user_can_compose_company_email(user):
        return jsonify({"success": False, "message": "The company administrator has not granted you email compose permission."}), 403
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""SELECT id, recipient_email, subject, body_text, status, sender_email
                , employee_recipient_ids
                FROM gmail_email_history WHERE id=%s AND tenant_id=%s AND created_by=%s""",
                (email_id, user[5], user[0]))
            row = cursor.fetchone()
    if not row:
        return jsonify({"success": False, "message": "Email draft not found."}), 404
    return jsonify({"success": True, "draft": {
        "id": row[0], "to": row[1] or "",
        "employee_ids": stored_employee_recipient_ids(row[6]),
        "recipient_display": email_recipient_display(stored_employee_recipient_ids(row[6]), row[1]),
        "subject": row[2], "body": row[3], "status": row[4], "sender_email": row[5]
    }})


@app.route("/api/gmail/history", methods=["GET"])
def gmail_email_history():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] not in ("tenant_admin", "employee"):
        return jsonify({"success": False, "message": "A company workspace is required."}), 403
    if not user_can_compose_company_email(user):
        return jsonify({"success": False, "message": "The company administrator has not granted you email compose permission."}), 403
    owner_filter = "" if user[3] == "tenant_admin" else " AND created_by=%s"
    params = (user[5],) if user[3] == "tenant_admin" else (user[5], user[0])
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(f"""SELECT id, created_by, sender_identity, sender_email, recipient_email,
                subject, status, provider_message_id, failure_code, sent_at, created_at,
                employee_recipient_ids
                FROM gmail_email_history WHERE tenant_id=%s{owner_filter}
                ORDER BY created_at DESC LIMIT 100""", params)
            rows = cursor.fetchall()
    return jsonify({"success": True, "emails": [{
        "id": row[0], "created_by": row[1], "sender_identity": row[2],
        "sender_email": row[3],
        "to": email_recipient_display(stored_employee_recipient_ids(row[11]), row[4]),
        "employee_ids": stored_employee_recipient_ids(row[11]),
        "subject": row[5], "status": row[6],
        "provider_message_id": row[7], "failure_code": row[8],
        "sent_at": row[9].isoformat() if row[9] else None,
        "created_at": row[10].isoformat()
    } for row in rows]})


@app.route("/api/gmail/draft", methods=["POST"])
def gmail_ai_draft():
    user, error = require_active_workspace()
    if error:
        return error
    if not user_can_compose_company_email(user):
        return jsonify({"success": False, "message": "The company administrator has not granted you email compose permission."}), 403
    data = request.get_json(silent=True) or {}
    prompt = str(data.get("prompt") or "").strip()
    if not prompt or len(prompt) > 5000:
        return jsonify({"success": False, "message": "Describe the email in 1–5000 characters."}), 400
    recipient = str(data.get("to") or "").strip()
    try:
        employee_ids = normalize_employee_recipient_ids(data.get("employee_ids", []))
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    if employee_ids and user[3] != "tenant_admin":
        return jsonify({"success": False, "message": "Only the company administrator can send to employee groups."}), 403
    if employee_ids and recipient:
        return jsonify({"success": False, "message": "Choose either one email address or selected employees, not both."}), 400
    if not employee_ids and (not valid_email(recipient) or len(recipient) > 254):
        return jsonify({"success": False, "message": "Enter a valid recipient email address."}), 400
    recipient_name = str(data.get("recipient_name") or "").strip()
    employee_recipients = []
    if employee_ids:
        try:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    employee_recipients = resolve_employee_email_recipients(cursor, user[5], employee_ids)
        except ValueError as exc:
            return jsonify({"success": False, "message": str(exc)}), 400
        recipient_name = employee_recipients[0]["name"] if len(employee_recipients) == 1 else "Team"
    try:
        sender_details = email_sender_details(user)
        generated = generate_email_draft(
            prompt,
            business_name=sender_details["company_name"],
            sender_name=sender_details["sender_name"],
            sender_email=sender_details["sender_email"],
            sender_role=sender_details["sender_role"],
            sender_job_title=sender_details["sender_job_title"],
            company_name=sender_details["company_name"],
            recipient_email=recipient,
            recipient_name=recipient_name,
        )
        draft = with_business_email_signature(generated["body"], user)
    except Exception as exc:
        app.logger.warning("Gmail draft generation failed (%s)", type(exc).__name__)
        return jsonify({"success": False, "message": f"AI email drafting failed: {str(exc)[:400]}"}), 503
    try:
        sender_identity, _signature = email_sender_identity(user)
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""INSERT INTO gmail_email_history
                    (tenant_id, created_by, sender_identity, sender_email, recipient_email,
                     subject, body_text, employee_recipient_ids, status)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,'DRAFT') RETURNING id""",
                    (user[5], user[0], sender_identity, sender_details["sender_email"],
                     recipient or None, generated["subject"], draft, json.dumps(employee_ids)))
                email_id = cursor.fetchone()[0]
        return jsonify({
            "success": True,
            "email_id": email_id,
            "subject": generated["subject"],
            "recipient_email": recipient,
            "recipient_name": recipient_name if employee_ids else generated["recipient_name"],
            "employee_ids": employee_ids,
            "recipient_count": len(employee_ids),
            "body": draft,
            "sender_name": sender_details["sender_name"],
            "sender_email": sender_details["sender_email"],
            "company_name": sender_details["company_name"],
            "email_type": generated["email_type"],
            "status": "DRAFT",
        })
    except Exception as exc:
        app.logger.warning("Gmail draft persistence failed (%s)", type(exc).__name__)
        return jsonify({"success": False, "message": "The email draft was generated but could not be saved. Check database availability and try again."}), 503


@app.route("/api/gmail/send", methods=["POST"])
def gmail_send_message():
    user, error = require_active_workspace()
    if error:
        return error
    if not user_can_compose_company_email(user):
        return jsonify({"success": False, "message": "The company administrator has not granted you email compose permission."}), 403
    data = request.get_json(silent=True) or {}
    email_id = data.get("email_id")
    to_address = str(data.get("to") or "").strip()
    subject = str(data.get("subject") or "").strip()
    body = str(data.get("body") or "").strip()
    if not email_id:
        return jsonify({"success": False, "message": "Save this email as a draft before sending."}), 400
    try:
        email_id = int(email_id)
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "Invalid email draft identifier."}), 400
    if len(to_address) > 254 or not subject or len(subject) > 250 or not body or len(body) > 20000:
        return jsonify({"success": False, "message": "Enter a valid subject and email body."}), 400
    sender_identity, _signature = email_sender_identity(user)
    signed_body = with_business_email_signature(body, user)
    if len(signed_body) > 24000:
        return jsonify({"success": False, "message": "The email including your company signature is too long."}), 400

    employee_ids = []
    bcc_recipients = []
    recipient_storage = to_address
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""SELECT status, employee_recipient_ids FROM gmail_email_history
                WHERE id=%s AND tenant_id=%s AND created_by=%s FOR UPDATE""",
                (email_id, user[5], user[0]))
            saved_email = cursor.fetchone()
            if not saved_email:
                return jsonify({"success": False, "message": "Email draft not found."}), 404
            if saved_email[0] in ("SENT", "SENDING"):
                return jsonify({"success": False, "message": "This email is already sent or being processed. Check sending history before retrying."}), 409
            if saved_email[0] not in ("DRAFT", "FAILED"):
                return jsonify({"success": False, "message": "This email is not in a sendable state."}), 409
            employee_ids = stored_employee_recipient_ids(saved_email[1])
            if employee_ids:
                if user[3] != "tenant_admin":
                    return jsonify({"success": False, "message": "Only the company administrator can send to employee groups."}), 403
                if to_address:
                    return jsonify({"success": False, "message": "This draft is addressed to selected employees; clear the individual recipient before sending."}), 400
                try:
                    bcc_recipients = resolve_employee_email_recipients(cursor, user[5], employee_ids)
                except ValueError as exc:
                    return jsonify({"success": False, "message": str(exc)}), 400
                recipient_storage = "undisclosed-recipients:;"
            elif not valid_email(to_address):
                return jsonify({"success": False, "message": "Enter a valid recipient email address."}), 400
            cursor.execute("""UPDATE gmail_email_history SET recipient_email=%s, subject=%s,
                body_text=%s, sender_identity=%s, employee_recipient_ids=%s::jsonb,
                bcc_recipient_emails=%s::jsonb, status='SENDING', failure_code=NULL,
                updated_at=NOW() WHERE id=%s AND tenant_id=%s AND created_by=%s""",
                (recipient_storage, subject, signed_body, sender_identity, json.dumps(employee_ids),
                 json.dumps([recipient["email"] for recipient in bcc_recipients]),
                 email_id, user[5], user[0]))
    provider_confirmed = False
    try:
        sender, access_token = gmail_credentials_for_user(user)
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""UPDATE gmail_email_history SET sender_email=%s, updated_at=NOW()
                    WHERE id=%s AND tenant_id=%s AND status='SENDING'""",
                    (sender, email_id, user[5]))
        message = EmailMessage()
        message["To"] = "undisclosed-recipients:;" if bcc_recipients else to_address
        if bcc_recipients:
            message["Bcc"] = ", ".join(recipient["email"] for recipient in bcc_recipients)
        message["Subject"] = subject
        message.set_content(signed_body)
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode().rstrip("=")
        result = gmail_api_request(access_token, "messages/send", {"raw": raw})
        provider_confirmed = bool(result.get("id"))
        if not result.get("id"):
            raise GmailDeliveryError("GMAIL_RESULT_UNKNOWN", "Google returned no message ID. Check the Gmail Sent folder before retrying.")
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""UPDATE gmail_email_history SET status='SENT', sender_email=%s,
                    provider_message_id=%s, sent_at=NOW(), updated_at=NOW(), failure_code=NULL
                    WHERE id=%s AND tenant_id=%s AND status='SENDING'""",
                    (sender, result["id"], email_id, user[5]))
                if cursor.rowcount != 1:
                    raise RuntimeError("Gmail accepted the message but the send record could not be finalized.")
                cursor.execute("""INSERT INTO gmail_message_records
                    (tenant_id, provider_message_id, thread_id, direction, sender_email, recipient_email, subject, body_text, message_date)
                    VALUES (%s,%s,%s,'outbound',%s,%s,%s,%s,NOW()) ON CONFLICT DO NOTHING""",
                    (user[5], result["id"], result.get("threadId"), sender, recipient_storage, subject, signed_body))
                recipient_audit = (
                    f"{len(bcc_recipients)} employee(s) by BCC"
                    if bcc_recipients else to_address
                )
                cursor.execute("""INSERT INTO audit_logs
                    (tenant_id, actor_user_id, actor_role, action, resource_type, resource_id, description)
                    VALUES (%s,%s,%s,'email.sent','email',%s,%s)""",
                    (user[5], user[0], user[3], str(email_id), f"Email sent to {recipient_audit}"))
        message_text = (
            f"Email sent to {len(bcc_recipients)} selected employees using BCC."
            if bcc_recipients else f"Email sent successfully to {to_address}."
        )
        return jsonify({
            "success": True, "status": "SENT", "message": message_text,
            "email_id": email_id, "message_id": result["id"], "from": sender,
            "recipient_count": len(bcc_recipients) if bcc_recipients else 1,
        })
    except GmailDeliveryError as exc:
        uncertain = exc.code in {"GMAIL_UNREACHABLE", "GMAIL_RESULT_UNKNOWN"} or exc.code.startswith("GMAIL_HTTP_5")
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""UPDATE gmail_email_history SET status=%s, failure_code=%s,
                    updated_at=NOW() WHERE id=%s AND tenant_id=%s AND status='SENDING'""",
                    ("SENDING" if uncertain else "FAILED", exc.code, email_id, user[5]))
        if uncertain:
            return jsonify({"success": False, "status": "SENDING", "error_code": exc.code,
                            "message": f"Gmail's delivery result is uncertain. {exc} Check Gmail Sent before retrying.", "email_id": email_id}), 502
        return jsonify({"success": False, "status": "FAILED", "error_code": exc.code,
                        "message": f"Email was not sent. {exc}", "email_id": email_id}), 502
    except Exception as exc:
        app.logger.exception("Gmail send operation failed for email record %s", email_id)
        if not provider_confirmed:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("""UPDATE gmail_email_history SET status='FAILED', failure_code='EMAIL_SEND_FAILED',
                        updated_at=NOW() WHERE id=%s AND tenant_id=%s AND status='SENDING'""", (email_id, user[5]))
            return jsonify({"success": False, "status": "FAILED", "error_code": "EMAIL_SEND_FAILED",
                            "message": "Email was not sent. Check the Gmail connection and server error log, then retry.", "email_id": email_id}), 502
        return jsonify({"success": False, "status": "SENDING", "error_code": "EMAIL_RESULT_UNCERTAIN",
                        "message": "Email delivery or result recording could not be confirmed. Check Gmail Sent and sending history before retrying.", "email_id": email_id}), 502


@app.route("/api/integrations/meta/callback", methods=["GET"])
def meta_oauth_callback():
    try:
        pending = complete_oauth_state("meta")
        oauth_error = provider_oauth_error_result()
        if oauth_error:
            result, reason = oauth_error
            return provider_result_redirect("meta", result, reason)
        code = request.args.get("code", "").strip()
        if not code:
            raise ValueError("Meta did not return an authorization code.")
        version = os.getenv("META_GRAPH_VERSION", "v27.0").strip()
        base = f"https://graph.facebook.com/{version}"
        token_data = integration_api_json(base + "/oauth/access_token", params={
            "client_id": os.getenv("META_APP_ID", ""), "client_secret": os.getenv("META_APP_SECRET", ""),
            "redirect_uri": os.getenv("META_REDIRECT_URI", ""), "code": code,
        })
        user_token = token_data.get("access_token")
        if not user_token:
            raise RuntimeError("Meta did not issue an access token.")
        long_token_data = integration_api_json(base + "/oauth/access_token", params={
            "grant_type": "fb_exchange_token", "client_id": os.getenv("META_APP_ID", ""),
            "client_secret": os.getenv("META_APP_SECRET", ""), "fb_exchange_token": user_token,
        })
        user_token = long_token_data.get("access_token", user_token)
        meta_expires = int(long_token_data.get("expires_in", token_data.get("expires_in", 0)))
        granted_permissions = integration_api_json(base + "/me/permissions", bearer=user_token).get("data", [])
        granted_names = {
            item.get("permission") for item in granted_permissions
            if item.get("status") == "granted"
        }
        if "pages_show_list" not in granted_names:
            raise RuntimeError("Meta did not grant pages_show_list permission.")
        accounts = integration_api_json(base + "/me/accounts", params={
            "fields": "id,name,access_token", "limit": "100",
        }, bearer=user_token).get("data", [])
        if not accounts:
            raise RuntimeError("Meta returned no Pages. The account needs a Page and the requested permissions.")
        records = []
        for page in accounts:
            page_id, page_name, page_token = page.get("id"), page.get("name"), page.get("access_token")
            if not page_id or not page_token:
                continue
            credentials = {"page_access_token": page_token, "user_access_token": user_token}
            expires_at = datetime.now(timezone.utc) + timedelta(seconds=meta_expires) if meta_expires else None
            records.append((pending["tenant_id"], "meta", page_id, page_name or page_id, credentials, {"page_id": str(page_id)}, pending["user_id"], expires_at))
        if not records:
            raise RuntimeError("Meta did not return usable Page credentials.")
        store_provider_connections(records)
        return provider_result_redirect("meta", "connected")
    except Exception as exc:
        reason = oauth_failure_reason(exc)
        app.logger.warning("Meta OAuth callback failed (%s; reason=%s)", type(exc).__name__, reason)
        return provider_result_redirect("meta", "error", reason)


@app.route("/api/integrations/instagram/callback", methods=["GET"])
def instagram_oauth_callback():
    try:
        oauth_error = provider_oauth_error_result()
        if oauth_error:
            result, reason = oauth_error
            return provider_result_redirect("instagram", result, reason)
        pending = complete_oauth_state("instagram")

        code = request.args.get("code", "").strip()
        if not code:
            raise ValueError("Instagram did not return an authorization code.")
        app_id = os.getenv("INSTAGRAM_APP_ID", "").strip()
        app_secret = os.getenv("INSTAGRAM_APP_SECRET", "").strip()
        redirect_uri = os.getenv("INSTAGRAM_REDIRECT_URI", "").strip()
        if not app_id or not app_secret or not redirect_uri:
            raise RuntimeError("Instagram Login credentials are not configured.")
        short_response = integration_api_json("https://api.instagram.com/oauth/access_token", form={
            "client_id": app_id,
            "client_secret": app_secret,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
            "code": code,
        }, multipart=True)
        short_data = short_response.get("data")
        short_token = short_data[0] if isinstance(short_data, list) and short_data else short_response
        short_access_token = short_token.get("access_token")
        short_user_id = str(short_token.get("user_id", "")).strip()
        if not short_access_token or not short_user_id:
            raise RuntimeError("Instagram did not return an access token and account ID.")

        long_token = integration_api_json("https://graph.instagram.com/access_token", params={
            "grant_type": "ig_exchange_token",
            "client_secret": app_secret,
            "access_token": short_access_token,
        })
        access_token = long_token.get("access_token")
        if not access_token:
            raise RuntimeError("Instagram did not issue a long-lived access token.")

        version = os.getenv("INSTAGRAM_GRAPH_VERSION", "v27.0").strip()
        profile_response = integration_api_json(f"https://graph.instagram.com/{version}/me", params={
            "fields": "user_id,username,account_type,name,profile_picture_url",
            "access_token": access_token,
        })
        profile_data = profile_response.get("data")
        profile = profile_data[0] if isinstance(profile_data, list) and profile_data else profile_response
        instagram_id = str(profile.get("user_id") or short_user_id).strip()
        if instagram_id != short_user_id:
            raise RuntimeError("Instagram returned inconsistent account IDs during token exchange.")
        username = str(profile.get("username") or "").strip()
        if not username:
            raise RuntimeError("Instagram did not return the account username.")
        account_type = str(profile.get("account_type") or "").strip().upper()
        if account_type == "PERSONAL":
            raise RuntimeError("Personal Instagram accounts cannot publish via API. Switch to an Instagram Business or Creator account.")

        expires_in = int(long_token.get("expires_in", 0))
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=expires_in) if expires_in else None
        granted_scopes = normalize_scopes(
            short_token.get("permissions")
            or os.getenv("INSTAGRAM_OAUTH_SCOPES", "instagram_business_basic,instagram_business_content_publish")
        )
        store_provider_connection(
            pending["tenant_id"], "instagram", instagram_id, f"@{username}",
            {"access_token": access_token, "token_type": long_token.get("token_type", "bearer")},
            {
                "instagram_id": instagram_id,
                "username": username,
                "name": str(profile.get("name") or "").strip(),
                "account_type": account_type or "BUSINESS",
                "profile_picture_url": str(profile.get("profile_picture_url") or "").strip(),
                "scopes": granted_scopes,
                "login_method": "instagram_login",
                "token_issued_at": now.isoformat(),
            },
            pending["user_id"], expires_at,
        )
        return provider_result_redirect("instagram", "connected")
    except Exception as exc:
        reason = oauth_failure_reason(exc)
        app.logger.warning("Instagram OAuth callback failed (%s; reason=%s)", type(exc).__name__, reason)
        return provider_result_redirect("instagram", "error", reason)


@app.route("/api/integrations/tiktok/callback", methods=["GET"])
def tiktok_oauth_callback():
    try:
        pending = complete_oauth_state("tiktok")
        if request.args.get("error"):
            return provider_result_redirect("tiktok", "cancelled")
        token_data = integration_api_json("https://open.tiktokapis.com/v2/oauth/token/", form={
            "client_key": os.getenv("TIKTOK_CLIENT_KEY", ""), "client_secret": os.getenv("TIKTOK_CLIENT_SECRET", ""),
            "code": request.args.get("code", ""), "grant_type": "authorization_code",
            "redirect_uri": os.getenv("TIKTOK_REDIRECT_URI", ""),
        })
        access_token = token_data.get("access_token")
        open_id = str(token_data.get("open_id", "")).strip()
        if not access_token or not open_id:
            raise RuntimeError("TikTok did not issue usable account credentials.")
        profile = integration_api_json("https://open.tiktokapis.com/v2/user/info/", params={"fields": "open_id,display_name,avatar_url"}, bearer=access_token)
        user_info = (profile.get("data") or {}).get("user") or {}
        account_name = user_info.get("display_name") or open_id
        expires = datetime.now(timezone.utc) + timedelta(seconds=int(token_data.get("expires_in", 0))) if token_data.get("expires_in") else None
        store_provider_connection(pending["tenant_id"], "tiktok", open_id, account_name,
            {"access_token": access_token, "refresh_token": token_data.get("refresh_token"), "token_type": "Bearer"},
            {"avatar_url": user_info.get("avatar_url"), "scopes": os.getenv("TIKTOK_OAUTH_SCOPES", "user.info.basic,video.publish")}, pending["user_id"], expires)
        return provider_result_redirect("tiktok", "connected")
    except Exception as exc:
        app.logger.warning("TikTok OAuth callback failed (%s)", type(exc).__name__)
        return provider_result_redirect("tiktok", "error")


@app.route("/api/integrations/<provider>/<path:account_id>", methods=["DELETE"])
def disconnect_provider(provider, account_id):
    if provider not in {"google", "meta", "instagram", "tiktok"}:
        return jsonify({"success": False, "message": "Unsupported provider."}), 404
    user, error = require_integration_admin()
    if error:
        return error
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM provider_connections WHERE tenant_id=%s AND provider=%s AND external_account_id=%s RETURNING external_account_id, metadata", (user[5], provider, account_id))
            deleted = cursor.fetchone()
            if not deleted:
                return jsonify({"success": False, "message": "Connection not found."}), 404
            if provider == "meta":
                cursor.execute("UPDATE social_accounts SET status='disconnected',updated_at=NOW() WHERE tenant_id=%s AND platform='facebook' AND external_account_id=%s", (user[5], deleted[0]))
                instagram_id = (deleted[1] or {}).get("instagram_id")
                if instagram_id:
                    cursor.execute("UPDATE social_accounts SET status='disconnected',updated_at=NOW() WHERE tenant_id=%s AND platform='instagram' AND external_account_id=%s", (user[5], str(instagram_id)))
            else:
                cursor.execute("UPDATE social_accounts SET status='disconnected',updated_at=NOW() WHERE tenant_id=%s AND platform=%s AND external_account_id=%s", (user[5], provider, deleted[0]))
    return jsonify({"success": True})

@app.route("/api/dashboard/summary", methods=["GET"])
def dashboard_summary():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] == "super_admin":
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) FROM tenants")
                tenants = cursor.fetchone()[0]
                cursor.execute("SELECT COUNT(*) FROM users")
                users = cursor.fetchone()[0]
        return jsonify({"success": True, "summary": {
            "tenants": tenants, "users": users
        }})

    tenant_id = user[5]
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM content_drafts WHERE tenant_id = %s", (tenant_id,))
            drafts = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM scheduled_posts WHERE tenant_id = %s", (tenant_id,))
            scheduled = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM scheduled_posts WHERE tenant_id = %s AND status = 'published'", (tenant_id,))
            published = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM content_drafts WHERE tenant_id = %s AND status = 'pending_approval'", (tenant_id,))
            pending = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM social_accounts WHERE tenant_id = %s AND status = 'connected'", (tenant_id,))
            connected = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM employees WHERE tenant_id = %s AND status = 'active'", (tenant_id,))
            employees = cursor.fetchone()[0]

    return jsonify({"success": True, "summary": {
        "drafts": drafts,
        "scheduled": scheduled,
        "published": published,
        "pending_approval": pending,
        "social_accounts": connected,
        "employees": employees
    }})


@app.route("/api/social/accounts", methods=["GET"])
def social_accounts_status():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] == "super_admin":
        return jsonify({"success": True, "accounts": [], "configured": False})

    platforms = ("facebook", "instagram", "tiktok")
    now = datetime.now(timezone.utc)
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT platform, account_name, status, external_account_id, updated_at
                FROM social_accounts
                WHERE tenant_id = %s
                ORDER BY updated_at DESC
            """, (user[5],))
            rows = cursor.fetchall()
            cursor.execute("""
                SELECT provider, external_account_id, account_name, metadata, expires_at
                FROM provider_connections
                WHERE tenant_id = %s AND provider IN ('meta', 'instagram', 'tiktok')
                ORDER BY updated_at DESC
            """, (user[5],))
            conn_rows = cursor.fetchall()

    conn_by_platform = {}
    for provider, ext_id, acc_name, metadata, expires_at in conn_rows:
        plat = "facebook" if provider == "meta" else provider
        conn_by_platform.setdefault(plat, []).append({
            "account_id": ext_id,
            "account_name": acc_name,
            "metadata": metadata or {},
            "expires_at": expires_at,
            "expired": bool(expires_at and expires_at <= now),
            "scopes": normalize_scopes((metadata or {}).get("scopes")),
        })

    found = {}
    for row in rows:
        found.setdefault(row[0], row)

    accounts = []
    for platform in platforms:
        conns = conn_by_platform.get(platform, [])
        row = found.get(platform)
        if conns:
            primary = conns[0]
            expired = all(item["expired"] for item in conns)
            status = "expired" if expired else "connected"
            if expired:
                msg = f"{platform.capitalize()} token expired. Reconnect in Social Accounts."
            elif platform == "instagram" and "instagram_business_content_publish" not in primary["scopes"]:
                msg = "Connected for profile read only. Reconnect with instagram_business_content_publish to publish."
            else:
                msg = f"Connected as {primary['account_name']}."
            accounts.append({
                "platform": platform,
                "account_name": primary["account_name"],
                "account_id": primary["account_id"],
                "status": status,
                "expires_at": primary["expires_at"].isoformat() if primary["expires_at"] else None,
                "scopes": primary["scopes"],
                "message": msg,
            })
        else:
            accounts.append({
                "platform": platform,
                "account_name": row[1] if row else None,
                "account_id": row[3] if row else None,
                "status": "disconnected",
                "expires_at": None,
                "scopes": [],
                "message": f"{platform.capitalize()} is not connected.",
            })
    configured = any(item["status"] == "connected" for item in accounts)

    return jsonify({"success": True, "accounts": accounts, "configured": configured})


@app.route("/api/security/events", methods=["GET"])
def security_event_feed():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] != "tenant_admin":
        return jsonify({"success": False, "message": "CEO permission required."}), 403
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT id, event_type, severity, description, created_at
                FROM security_events
                WHERE tenant_id = %s AND created_at >= NOW() - INTERVAL '30 days'
                ORDER BY created_at DESC LIMIT 100
            """, (user[5],))
            rows = cursor.fetchall()
            cursor.execute("""
                SELECT COUNT(*) FILTER (WHERE severity IN ('medium', 'high', 'critical')),
                       COUNT(*) FILTER (WHERE event_type IN ('login_success', 'login_failed'))
                FROM security_events
                WHERE tenant_id = %s AND created_at >= NOW() - INTERVAL '30 days'
            """, (user[5],))
            counts = cursor.fetchone()
            cursor.execute("""
                SELECT COUNT(*) FROM social_accounts
                WHERE tenant_id = %s AND status = 'connected'
            """, (user[5],))
            connected = cursor.fetchone()[0]
    return jsonify({
        "success": True,
        "summary": {"alerts": counts[0], "logins": counts[1], "connected_apps": connected},
        "events": [{
            "id": row[0], "event_type": row[1], "severity": row[2],
            "description": row[3], "created_at": row[4].isoformat(),
        } for row in rows],
    })


ACCOUNT_TYPES = {"asset", "liability", "equity", "revenue", "expense"}
DEFAULT_CHART_OF_ACCOUNTS = (
    ("1000", "Cash", "asset"),
    ("1100", "Accounts Receivable", "asset"),
    ("1500", "Equipment", "asset"),
    ("2000", "Accounts Payable", "liability"),
    ("3000", "Owner Equity", "equity"),
    ("4000", "Sales Revenue", "revenue"),
    ("5000", "Cost of Goods Sold", "expense"),
    ("6000", "Operating Expense", "expense"),
)


def require_accounting_admin():
    user, error = require_active_workspace()
    if error:
        return None, error
    if user[3] != "tenant_admin" or not user[5]:
        return None, (jsonify({
            "success": False,
            "message": "Company administrator permission is required for accounting.",
        }), 403)
    return user, None


def accounting_report_data(cursor, tenant_id, start_date, end_date):
    cursor.execute("""
        SELECT a.account_code, a.account_name, a.account_type,
               SUM(CASE WHEN a.account_type = 'revenue'
                        THEN l.credit - l.debit
                        ELSE l.debit - l.credit END)
        FROM accounting_accounts a
        JOIN accounting_journal_lines l
          ON l.tenant_id = a.tenant_id AND l.account_id = a.id
        JOIN accounting_journal_entries e
          ON e.tenant_id = l.tenant_id AND e.id = l.journal_entry_id
        WHERE a.tenant_id = %s
          AND a.account_type IN ('revenue', 'expense')
          AND e.entry_date BETWEEN %s AND %s
        GROUP BY a.id, a.account_code, a.account_name, a.account_type
        ORDER BY a.account_code
    """, (tenant_id, start_date, end_date))
    rows = cursor.fetchall()
    revenue = []
    expenses = []
    for code, name, account_type, amount in rows:
        value = Decimal(amount)
        if not value:
            continue
        item = {
            "account_code": code,
            "account_name": name,
            "amount": f"{value:.2f}",
        }
        (revenue if account_type == "revenue" else expenses).append(item)

    revenue_total = sum((Decimal(row["amount"]) for row in revenue), Decimal("0"))
    expense_total = sum((Decimal(row["amount"]) for row in expenses), Decimal("0"))
    return {
        "from_date": start_date.isoformat(),
        "to_date": end_date.isoformat(),
        "revenue": revenue,
        "expenses": expenses,
        "total_revenue": f"{revenue_total:.2f}",
        "total_expenses": f"{expense_total:.2f}",
        "net_profit": f"{revenue_total - expense_total:.2f}",
    }


def accounting_report_dates():
    today = date.today()
    raw_start = request.args.get("from", f"{today.year}-01-01")
    raw_end = request.args.get("to", today.isoformat())
    try:
        start_date = date.fromisoformat(raw_start)
        end_date = date.fromisoformat(raw_end)
    except (TypeError, ValueError):
        return None, None, (jsonify({
            "success": False,
            "message": "Report dates must use YYYY-MM-DD format.",
        }), 400)
    if start_date > end_date:
        return None, None, (jsonify({
            "success": False,
            "message": "The report start date must not be after its end date.",
        }), 400)
    return start_date, end_date, None


@app.route("/api/accounting/accounts", methods=["GET", "POST"])
def accounting_accounts():
    user, error = require_accounting_admin()
    if error:
        return error

    tenant_id = user[5]
    with get_connection() as connection:
        with connection.cursor() as cursor:
            if request.method == "POST":
                data = get_request_data()
                if not isinstance(data, dict):
                    return jsonify({"success": False, "message": "A JSON object is required."}), 400
                code = str(data.get("account_code") or "").strip().upper()
                name = str(data.get("account_name") or "").strip()
                account_type = str(data.get("account_type") or "").strip().lower()
                if (not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,19}", code)
                        or not name or len(name) > 120 or account_type not in ACCOUNT_TYPES):
                    return jsonify({
                        "success": False,
                        "message": "Enter a valid code, account name, and account type.",
                    }), 400
                cursor.execute("""
                    INSERT INTO accounting_accounts
                        (tenant_id, account_code, account_name, account_type, created_by)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (tenant_id, account_code) DO NOTHING
                    RETURNING id, account_code, account_name, account_type, is_active
                """, (tenant_id, code, name, account_type, user[0]))
                row = cursor.fetchone()
                if not row:
                    return jsonify({
                        "success": False,
                        "message": "An account with that code already exists.",
                    }), 409
                return jsonify({"success": True, "account": {
                    "id": row[0], "account_code": row[1], "account_name": row[2],
                    "account_type": row[3], "is_active": row[4],
                }}), 201

            cursor.executemany("""
                INSERT INTO accounting_accounts
                    (tenant_id, account_code, account_name, account_type, created_by)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (tenant_id, account_code) DO NOTHING
            """, [
                (tenant_id, code, name, account_type, user[0])
                for code, name, account_type in DEFAULT_CHART_OF_ACCOUNTS
            ])
            cursor.execute("""
                SELECT id, account_code, account_name, account_type, is_active
                FROM accounting_accounts
                WHERE tenant_id = %s
                ORDER BY account_code
            """, (tenant_id,))
            rows = cursor.fetchall()
    return jsonify({"success": True, "accounts": [{
        "id": row[0], "account_code": row[1], "account_name": row[2],
        "account_type": row[3], "is_active": row[4],
    } for row in rows]})


    def classify_simple_transaction(direction, description, category):
        text = f"{description} {category}".lower()
        if direction == "transfer":
            return ("1010", "Bank", "Transfer between accounts", "high")
        if direction == "money_in":
            if any(word in text for word in ("loan", "borrow", "liability", "bank loan")):
                return ("2000", "Accounts Payable", "Recorded as a liability rather than revenue", "high")
            if any(word in text for word in ("owner", "capital", "investment", "invested")):
                return ("3000", "Owner Equity", "Recorded as owner capital rather than sales revenue", "high")
            return ("4000", "Sales Revenue", "Recorded as business income", "medium")
        if any(word in text for word in ("laptop", "computer", "equipment", "machine", "asset")):
            return ("1500", "Equipment", "Recorded as an asset purchase", "high")
        if any(word in text for word in ("rent", "lease")):
            return ("6000", "Operating Expense", "Rent payment recorded as an operating expense", "high")
        return ("6000", "Operating Expense", "Recorded as an operating expense", "low")


    @app.route("/api/accounting/transactions/classify", methods=["POST"])
    def accounting_classify_transaction():
        user, error = require_accounting_admin()
        if error:
            return error
        data = get_request_data()
        if not isinstance(data, dict):
            return jsonify({"success": False, "message": "A JSON object is required."}), 400
        direction = str(data.get("direction") or "").lower()
        if direction not in {"money_in", "money_out", "transfer"}:
            return jsonify({"success": False, "message": "Choose Money In, Money Out, or Transfer."}), 400
        description = str(data.get("description") or "").strip()
        category = str(data.get("category") or "").strip()
        code, name, explanation, confidence = classify_simple_transaction(direction, description, category)
        return jsonify({
            "success": True,
            "suggestion": {
                "account_code": code,
                "account_name": name,
                "explanation": explanation,
                "confidence": confidence,
            },
        })


    @app.route("/api/accounting/transactions", methods=["GET", "POST"])
    def accounting_transactions():
        user, error = require_accounting_admin()
        if error:
            return error
        tenant_id = user[5]
        if request.method == "POST":
            data = get_request_data()
            if not isinstance(data, dict):
                return jsonify({"success": False, "message": "A JSON object is required."}), 400
            direction = str(data.get("direction") or "").lower()
            description = str(data.get("description") or "").strip()
            payment_method = str(data.get("payment_method") or "").strip()[:40]
            counterparty = str(data.get("counterparty") or "").strip()[:160]
            notes = str(data.get("notes") or "").strip()[:5000]
            category_code = str(data.get("category_code") or "").strip().upper()[:20]
            try:
                entry_date = date.fromisoformat(str(data.get("entry_date") or ""))
                amount = Decimal(str(data.get("amount") or ""))
                if not amount.is_finite() or amount <= 0 or amount != amount.quantize(Decimal("0.01")):
                    raise InvalidOperation
            except (ValueError, InvalidOperation):
                return jsonify({"success": False, "message": "Enter a valid date and positive amount."}), 400
            if direction not in {"money_in", "money_out", "transfer"} or not description:
                return jsonify({"success": False, "message": "Choose a direction and enter a description."}), 400

            with get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("""
                        INSERT INTO accounting_accounts
                            (tenant_id, account_code, account_name, account_type)
                        VALUES
                            (%s, '1010', 'Bank', 'asset'),
                            (%s, '4000', 'Sales Revenue', 'revenue'),
                            (%s, '6000', 'Operating Expense', 'expense')
                        ON CONFLICT (tenant_id, account_code) DO NOTHING
                    """, (tenant_id, tenant_id, tenant_id))
                    cursor.execute("""
                        SELECT id, account_code, account_name, account_type
                        FROM accounting_accounts
                        WHERE tenant_id=%s AND is_active=TRUE
                    """, (tenant_id,))
                    accounts = {row[1]: {"id": row[0], "name": row[2], "type": row[3]} for row in cursor.fetchall()}
                    cash = accounts["1000"]
                    bank = accounts["1010"]
                    if direction == "money_in":
                        counter_account_code = category_code if category_code in accounts else "4000"
                    elif direction == "money_out":
                        counter_account_code = category_code if category_code in accounts else "6000"
                    else:
                        counter_account_code = "1010"
                    counter_account = accounts.get(counter_account_code)
                    if not counter_account:
                        return jsonify({"success": False, "message": "Choose a valid category account."}), 400

                    cursor.execute("""
                        INSERT INTO accounting_journal_entries
                            (tenant_id, entry_date, description, created_by)
                        VALUES (%s, %s, %s, %s)
                        RETURNING id
                    """, (tenant_id, entry_date, description, user[0]))
                    entry_id = cursor.fetchone()[0]
                    if direction == "money_in":
                        lines = [(cash["id"], amount, Decimal("0")), (counter_account["id"], Decimal("0"), amount)]
                    elif direction == "money_out":
                        lines = [(counter_account["id"], amount, Decimal("0")), (cash["id"], Decimal("0"), amount)]
                    else:
                        lines = [(bank["id"], amount, Decimal("0")), (cash["id"], Decimal("0"), amount)]
                    cursor.executemany("""
                        INSERT INTO accounting_journal_lines
                            (tenant_id, journal_entry_id, account_id, debit, credit)
                        VALUES (%s, %s, %s, %s, %s)
                    """, [(tenant_id, entry_id, account_id, debit, credit) for account_id, debit, credit in lines])
                    cursor.execute("""
                        INSERT INTO accounting_transactions
                            (tenant_id, journal_entry_id, direction, amount, category_code,
                             payment_method, counterparty, notes, created_by)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id
                    """, (tenant_id, entry_id, direction, amount, counter_account_code,
                          payment_method or None, counterparty or None, notes or None, user[0]))
                    transaction_id = cursor.fetchone()[0]
            return jsonify({
                "success": True,
                "transaction_id": transaction_id,
                "classification": classify_simple_transaction(direction, description, notes)[0:3],
            }), 201

        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT t.id, t.direction, t.amount, t.category_code, t.payment_method,
                           t.counterparty, t.notes, e.entry_date, e.description,
                           t.created_at
                    FROM accounting_transactions t
                    JOIN accounting_journal_entries e
                      ON e.tenant_id=t.tenant_id AND e.id=t.journal_entry_id
                    WHERE t.tenant_id=%s
                    ORDER BY e.entry_date DESC, t.created_at DESC
                    LIMIT 500
                """, (tenant_id,))
                rows = cursor.fetchall()
        return jsonify({"success": True, "transactions": [{
            "id": row[0], "direction": row[1], "amount": f"{row[2]:.2f}",
            "category_code": row[3], "payment_method": row[4], "counterparty": row[5],
            "notes": row[6], "entry_date": row[7].isoformat(), "description": row[8],
            "created_at": row[9].isoformat(),
        } for row in rows]})


    @app.route("/api/accounting/transactions/<int:transaction_id>", methods=["DELETE"])
    def delete_accounting_transaction(transaction_id):
        user, error = require_accounting_admin()
        if error:
            return error
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    DELETE FROM accounting_journal_entries
                    WHERE tenant_id=%s AND id=(
                        SELECT journal_entry_id FROM accounting_transactions
                        WHERE tenant_id=%s AND id=%s
                    )
                    RETURNING id
                """, (user[5], user[5], transaction_id))
                deleted = cursor.fetchone()
                if not deleted:
                    return jsonify({"success": False, "message": "Transaction not found."}), 404
        return jsonify({"success": True})


def classify_simple_transaction(direction, description, category=""):
    text = f"{description} {category}".lower()
    if direction == "transfer":
        return "1010", "Bank", "Transfer between accounts", "high"
    if direction == "money_in":
        if any(word in text for word in ("loan", "borrow", "liability", "bank loan")):
            return "2000", "Accounts Payable", "Recorded as a liability rather than revenue", "high"
        if any(word in text for word in ("owner", "capital", "investment", "invested")):
            return "3000", "Owner Equity", "Recorded as owner capital rather than sales revenue", "high"
        return "4000", "Sales Revenue", "Recorded as business income", "medium"
    if any(word in text for word in ("laptop", "computer", "equipment", "machine", "asset")):
        return "1500", "Equipment", "Recorded as an asset purchase", "high"
    if any(word in text for word in ("rent", "lease")):
        return "6000", "Operating Expense", "Rent payment recorded as an operating expense", "high"
    return "6000", "Operating Expense", "Recorded as an operating expense", "low"


@app.route("/api/accounting/transactions/classify", methods=["POST"])
def accounting_classify_transaction():
    user, error = require_accounting_admin()
    if error:
        return error
    data = get_request_data()
    if not isinstance(data, dict):
        return jsonify({"success": False, "message": "A JSON object is required."}), 400
    direction = str(data.get("direction") or "").lower()
    if direction not in {"money_in", "money_out", "transfer"}:
        return jsonify({"success": False, "message": "Choose Money In, Money Out, or Transfer."}), 400
    code, name, explanation, confidence = classify_simple_transaction(
        direction,
        str(data.get("description") or "").strip(),
        str(data.get("category") or "").strip(),
    )
    return jsonify({"success": True, "suggestion": {
        "account_code": code,
        "account_name": name,
        "explanation": explanation,
        "confidence": confidence,
    }})


@app.route("/api/accounting/transactions", methods=["GET", "POST"])
def accounting_transactions_route():
    user, error = require_accounting_admin()
    if error:
        return error
    tenant_id = user[5]
    if request.method == "POST":
        data = get_request_data()
        if not isinstance(data, dict):
            return jsonify({"success": False, "message": "A JSON object is required."}), 400
        direction = str(data.get("direction") or "").lower()
        description = str(data.get("description") or "").strip()
        category_code = str(data.get("category_code") or "").strip().upper()[:20]
        payment_method = str(data.get("payment_method") or "").strip()[:40]
        counterparty = str(data.get("counterparty") or "").strip()[:160]
        notes = str(data.get("notes") or "").strip()[:5000]
        try:
            entry_date = date.fromisoformat(str(data.get("entry_date") or ""))
            amount = Decimal(str(data.get("amount") or ""))
            if not amount.is_finite() or amount <= 0 or amount != amount.quantize(Decimal("0.01")):
                raise InvalidOperation
        except (ValueError, InvalidOperation):
            return jsonify({"success": False, "message": "Enter a valid date and positive amount."}), 400
        if direction not in {"money_in", "money_out", "transfer"} or not description:
            return jsonify({"success": False, "message": "Choose a direction and enter a description."}), 400
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    INSERT INTO accounting_accounts
                        (tenant_id, account_code, account_name, account_type)
                    VALUES
                        (%s, '1010', 'Bank', 'asset'),
                        (%s, '4000', 'Sales Revenue', 'revenue'),
                        (%s, '6000', 'Operating Expense', 'expense')
                    ON CONFLICT (tenant_id, account_code) DO NOTHING
                """, (tenant_id, tenant_id, tenant_id))
                cursor.execute("""
                    SELECT id, account_code, account_name, account_type
                    FROM accounting_accounts
                    WHERE tenant_id=%s AND is_active=TRUE
                """, (tenant_id,))
                accounts = {row[1]: row[0] for row in cursor.fetchall()}
                cash_id = accounts.get("1000")
                bank_id = accounts.get("1010")
                if cash_id is None:
                    return jsonify({"success": False, "message": "The Cash account is unavailable."}), 400
                if direction == "transfer":
                    counter_account_code = "1010"
                elif category_code and category_code in accounts:
                    counter_account_code = category_code
                else:
                    counter_account_code = "4000" if direction == "money_in" else "6000"
                counter_id = accounts.get(counter_account_code)
                if counter_id is None:
                    return jsonify({"success": False, "message": "Choose a valid category account."}), 400
                cursor.execute("""
                    INSERT INTO accounting_journal_entries
                        (tenant_id, entry_date, description, created_by)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id
                """, (tenant_id, entry_date, description, user[0]))
                entry_id = cursor.fetchone()[0]
                if direction == "money_in":
                    lines = [(cash_id, amount, Decimal("0")), (counter_id, Decimal("0"), amount)]
                elif direction == "money_out":
                    lines = [(counter_id, amount, Decimal("0")), (cash_id, Decimal("0"), amount)]
                else:
                    if bank_id is None:
                        return jsonify({"success": False, "message": "The Bank account is unavailable."}), 400
                    lines = [(bank_id, amount, Decimal("0")), (cash_id, Decimal("0"), amount)]
                cursor.executemany("""
                    INSERT INTO accounting_journal_lines
                        (tenant_id, journal_entry_id, account_id, debit, credit)
                    VALUES (%s, %s, %s, %s, %s)
                """, [(tenant_id, entry_id, account_id, debit, credit) for account_id, debit, credit in lines])
                cursor.execute("""
                    INSERT INTO accounting_transactions
                        (tenant_id, journal_entry_id, direction, amount, category_code,
                         payment_method, counterparty, notes, created_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                """, (tenant_id, entry_id, direction, amount, counter_account_code,
                      payment_method or None, counterparty or None, notes or None, user[0]))
                transaction_id = cursor.fetchone()[0]
        return jsonify({"success": True, "transaction_id": transaction_id,
                        "classification": classify_simple_transaction(direction, description, notes)[0:3]}), 201

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT t.id, t.direction, t.amount, t.category_code, t.payment_method,
                       t.counterparty, t.notes, e.entry_date, e.description, t.created_at
                FROM accounting_transactions t
                JOIN accounting_journal_entries e
                  ON e.tenant_id=t.tenant_id AND e.id=t.journal_entry_id
                WHERE t.tenant_id=%s
                ORDER BY e.entry_date DESC, t.created_at DESC
                LIMIT 500
            """, (tenant_id,))
            rows = cursor.fetchall()
    return jsonify({"success": True, "transactions": [{
        "id": row[0], "direction": row[1], "amount": f"{row[2]:.2f}",
        "category_code": row[3], "payment_method": row[4], "counterparty": row[5],
        "notes": row[6], "entry_date": row[7].isoformat(), "description": row[8],
        "created_at": row[9].isoformat(),
    } for row in rows]})


@app.route("/api/accounting/transactions/<int:transaction_id>", methods=["DELETE"])
def delete_accounting_transaction_route(transaction_id):
    user, error = require_accounting_admin()
    if error:
        return error
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                DELETE FROM accounting_journal_entries
                WHERE tenant_id=%s AND id=(
                    SELECT journal_entry_id FROM accounting_transactions
                    WHERE tenant_id=%s AND id=%s
                )
                RETURNING id
            """, (user[5], user[5], transaction_id))
            deleted = cursor.fetchone()
            if not deleted:
                return jsonify({"success": False, "message": "Transaction not found."}), 404
    return jsonify({"success": True})


@app.route("/api/accounting/journal-entries", methods=["POST"])
def create_accounting_journal_entry():
    user, error = require_accounting_admin()
    if error:
        return error

    data = get_request_data()
    if not isinstance(data, dict):
        return jsonify({"success": False, "message": "A JSON object is required."}), 400
    description = str(data.get("description") or "").strip()
    if not description or len(description) > 500:
        return jsonify({
            "success": False,
            "message": "Enter a description up to 500 characters.",
        }), 400
    try:
        entry_date = date.fromisoformat(str(data.get("entry_date") or ""))
    except ValueError:
        return jsonify({
            "success": False,
            "message": "Enter a valid journal date in YYYY-MM-DD format.",
        }), 400

    raw_lines = data.get("lines")
    if not isinstance(raw_lines, list) or not 2 <= len(raw_lines) <= 100:
        return jsonify({
            "success": False,
            "message": "A journal entry must contain between 2 and 100 lines.",
        }), 400

    lines = []
    debit_total = Decimal("0")
    credit_total = Decimal("0")
    for line in raw_lines:
        if not isinstance(line, dict):
            return jsonify({"success": False, "message": "Journal lines are invalid."}), 400
        account_id = line.get("account_id")
        if isinstance(account_id, bool) or not isinstance(account_id, int) or account_id < 1:
            return jsonify({"success": False, "message": "Select a valid account for every line."}), 400
        try:
            debit = Decimal(str(line.get("debit") or "0"))
            credit = Decimal(str(line.get("credit") or "0"))
            if not debit.is_finite() or not credit.is_finite():
                raise InvalidOperation
            if debit != debit.quantize(Decimal("0.01")) or credit != credit.quantize(Decimal("0.01")):
                raise InvalidOperation
            if debit > Decimal("999999999999.99") or credit > Decimal("999999999999.99"):
                raise InvalidOperation
        except (InvalidOperation, ValueError):
            return jsonify({"success": False, "message": "Amounts must be valid values with up to 2 decimal places."}), 400
        if debit < 0 or credit < 0 or ((debit > 0) == (credit > 0)):
            return jsonify({
                "success": False,
                "message": "Each line must have a positive debit or credit, but not both.",
            }), 400
        debit_total += debit
        credit_total += credit
        lines.append((account_id, debit, credit))

    if debit_total <= 0 or debit_total != credit_total:
        return jsonify({
            "success": False,
            "message": "Journal entry debits and credits must be equal and greater than zero.",
        }), 400

    tenant_id = user[5]
    with get_connection() as connection:
        with connection.cursor() as cursor:
            account_ids = sorted({line[0] for line in lines})
            cursor.execute("""
                SELECT id FROM accounting_accounts
                WHERE tenant_id = %s AND is_active = TRUE AND id = ANY(%s)
            """, (tenant_id, account_ids))
            if {row[0] for row in cursor.fetchall()} != set(account_ids):
                return jsonify({
                    "success": False,
                    "message": "One or more accounts are inactive or unavailable in this workspace.",
                }), 400

            cursor.execute("""
                INSERT INTO accounting_journal_entries
                    (tenant_id, entry_date, description, created_by)
                VALUES (%s, %s, %s, %s)
                RETURNING id
            """, (tenant_id, entry_date, description, user[0]))
            entry_id = cursor.fetchone()[0]
            cursor.executemany("""
                INSERT INTO accounting_journal_lines
                    (tenant_id, journal_entry_id, account_id, debit, credit)
                VALUES (%s, %s, %s, %s, %s)
            """, [
                (tenant_id, entry_id, account_id, debit, credit)
                for account_id, debit, credit in lines
            ])
            cursor.execute("""
                INSERT INTO audit_logs
                    (tenant_id, actor_user_id, actor_role, action, resource_type, resource_id, description)
                VALUES (%s, %s, %s, 'accounting.journal_entry_created',
                        'accounting_journal_entry', %s, %s)
            """, (tenant_id, user[0], user[3], str(entry_id), description))
    return jsonify({"success": True, "journal_entry_id": entry_id}), 201


@app.route("/api/accounting/ai-analysis", methods=["POST"])
def accounting_ai_analysis():
    user, error = require_accounting_admin()
    if error:
        return error
    period = str((get_request_data() or {}).get("period") or "today").lower()
    today = date.today()
    if period == "month":
        start_date = today.replace(day=1)
    elif period == "year":
        start_date = today.replace(month=1, day=1)
    else:
        start_date = today
    end_date = today
    with get_connection() as connection:
        with connection.cursor() as cursor:
            report = accounting_report_data(cursor, user[5], start_date, end_date)
    prompt = (
        f"Analyze this {period} profit and loss ledger for {start_date.isoformat()} "
        f"through {end_date.isoformat()}.\n"
        f"Revenue: {report['total_revenue']}. Expenses: {report['total_expenses']}.\n"
        f"Net profit: {report['net_profit']}.\n"
        f"Revenue accounts: {json.dumps(report['revenue'], default=str)}.\n"
        f"Expense accounts: {json.dumps(report['expenses'], default=str)}.\n"
        "Explain the result clearly, identify major cost or revenue areas, and suggest "
        "practical follow-up actions. Do not invent transactions or provide tax advice."
    )
    try:
        analysis = generate_with_qwen(
            command=prompt,
            intent="ANALYZE_DATA",
            platform="accounting",
            business_name=user[7] or user[6] or "",
            extra_details="Use the exact ledger totals supplied. Format topics as short bold headings.",
        )
        if not analysis:
            raise RuntimeError("The local AI model returned no analysis.")
    except Exception as exc:
        app.logger.warning("Accounting AI analysis unavailable: %s", type(exc).__name__)
        analysis = (
            f"**Ledger summary**\n"
            f"Revenue: {report['total_revenue']}\n"
            f"Expenses: {report['total_expenses']}\n"
            f"Net profit: {report['net_profit']}\n\n"
            "**Next steps**\n"
            "Review high-expense accounts, confirm revenue entries, and reconcile outstanding balances."
        )
    return jsonify({
        "success": True,
        "period": period,
        "analysis": analysis,
        "report": report,
    })


@app.route("/api/accounting/daily-summary/send-to-ceo", methods=["POST"])
def send_accounting_daily_summary():
    user, error = require_accounting_admin()
    if error:
        return error
    today = date.today()
    with get_connection() as connection:
        with connection.cursor() as cursor:
            report = accounting_report_data(cursor, user[5], today, today)
            cursor.execute("""
                SELECT email FROM users
                WHERE tenant_id=%s AND role='tenant_admin' AND account_status='active'
                ORDER BY id ASC
            """, (user[5],))
            ceo_emails = [row[0] for row in cursor.fetchall()]
    if not ceo_emails:
        return jsonify({"success": False, "message": "No active CEO account is available."}), 404
    try:
        sender, access_token = gmail_credentials_for_user(user)
    except Exception as exc:
        return jsonify({"success": False, "message": str(exc)}), 409
    subject = f"Daily business summary - {today.isoformat()}"
    body = (
        f"Daily sales and profit summary for {today.isoformat()}.\n\n"
        f"Total revenue: {report['total_revenue']}\n"
        f"Total expenses: {report['total_expenses']}\n"
        f"Net profit: {report['net_profit']}\n"
    )
    message = EmailMessage()
    message["To"] = ", ".join(ceo_emails)
    message["From"] = sender
    message["Subject"] = subject
    message.set_content(body)
    encoded = base64.urlsafe_b64encode(message.as_bytes(policy=policy.SMTP)).decode().rstrip("=")
    try:
        result = gmail_api_request(access_token, "messages/send", {"raw": encoded})
    except Exception as exc:
        return jsonify({"success": False, "message": f"Daily summary email failed: {exc}"}), 502
    return jsonify({
        "success": True,
        "provider_message_id": result.get("id"),
        "recipient_count": len(ceo_emails),
        "summary": report,
    })


@app.route("/api/accounting/reports/profit-and-loss", methods=["GET"])
@app.route("/api/accounting/reports/profit-and-loss.csv", methods=["GET"])
@app.route("/api/accounting/reports/profit-and-loss.pdf", methods=["GET"])
def accounting_profit_and_loss():
    user, error = require_accounting_admin()
    if error:
        return error
    start_date, end_date, error = accounting_report_dates()
    if error:
        return error

    with get_connection() as connection:
        with connection.cursor() as cursor:
            report = accounting_report_data(cursor, user[5], start_date, end_date)

    if request.path.endswith(".csv"):
        output = io.StringIO()
        writer = csv.writer(output)
        safe_cell = lambda value: (
            "'" + value if isinstance(value, str) and value.lstrip()[:1] in {"=", "+", "-", "@"}
            else value
        )
        writer.writerow(["Profit and Loss", report["from_date"], report["to_date"]])
        writer.writerow(["Section", "Account Code", "Account Name", "Amount"])
        for section, rows in (("Revenue", report["revenue"]), ("Expenses", report["expenses"])):
            for row in rows:
                writer.writerow([
                    section, row["account_code"], safe_cell(row["account_name"]), row["amount"],
                ])
        writer.writerow(["Total Revenue", "", "", report["total_revenue"]])
        writer.writerow(["Total Expenses", "", "", report["total_expenses"]])
        writer.writerow(["Net Profit", "", "", report["net_profit"]])
        return Response(
            output.getvalue(),
            content_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=profit-and-loss.csv"},
        )

    if request.path.endswith(".pdf"):
        output = io.BytesIO()
        document = SimpleDocTemplate(output, pagesize=letter)
        styles = getSampleStyleSheet()
        content = [
            Paragraph("Profit and Loss", styles["Title"]),
            Paragraph(f"{report['from_date']} to {report['to_date']}", styles["Normal"]),
            Spacer(1, 16),
        ]
        table_rows = [["Section", "Code", "Account", "Amount"]]
        for section, rows in (("Revenue", report["revenue"]), ("Expenses", report["expenses"])):
            table_rows.extend([
                [section, row["account_code"], row["account_name"], row["amount"]]
                for row in rows
            ])
        table_rows.extend([
            ["", "", "Total Revenue", report["total_revenue"]],
            ["", "", "Total Expenses", report["total_expenses"]],
            ["", "", "Net Profit", report["net_profit"]],
        ])
        table = Table(table_rows, colWidths=[90, 65, 260, 85], repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183153")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#ccd5e0")),
            ("ALIGN", (-1, 1), (-1, -1), "RIGHT"),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("BACKGROUND", (0, -3), (-1, -1), colors.HexColor("#eef3f8")),
            ("FONTNAME", (2, -3), (-1, -1), "Helvetica-Bold"),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ]))
        content.append(table)
        document.build(content)
        return Response(
            output.getvalue(),
            content_type="application/pdf",
            headers={"Content-Disposition": "attachment; filename=profit-and-loss.pdf"},
        )

    return jsonify({"success": True, "report": report})


@app.route("/api/analytics/summary", methods=["GET"])
def tenant_analytics_summary():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] != "tenant_admin":
        return jsonify({"success": False, "message": "CEO permission required."}), 403
    tenant_id = user[5]
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM content_drafts WHERE tenant_id = %s", (tenant_id,))
            drafts = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM scheduled_posts WHERE tenant_id = %s AND status IN ('scheduled', 'pending_approval')", (tenant_id,))
            scheduled = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM content_drafts WHERE tenant_id = %s AND status = 'pending_approval'", (tenant_id,))
            pending = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM scheduled_posts WHERE tenant_id = %s AND status = 'published'", (tenant_id,))
            published = cursor.fetchone()[0]
            cursor.execute("""
                SELECT platform, COUNT(*) FILTER (WHERE status = 'published'),
                       COUNT(*) FILTER (WHERE status IN ('scheduled', 'pending_approval'))
                FROM scheduled_posts WHERE tenant_id = %s GROUP BY platform ORDER BY platform
            """, (tenant_id,))
            platforms = cursor.fetchall()
            cursor.execute("""
                SELECT id, title, platform, content, scheduled_at, status,
                       published_at, external_post_id
                FROM scheduled_posts
                WHERE tenant_id=%s
                ORDER BY COALESCE(published_at, scheduled_at) DESC
                LIMIT 100
            """, (tenant_id,))
            post_rows = cursor.fetchall()
        posts = []
        meta_post_metrics = {}
        try:
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("""
                        SELECT credentials_ciphertext
                        FROM provider_connections
                        WHERE tenant_id=%s AND provider='meta'
                        ORDER BY updated_at DESC LIMIT 1
                    """, (tenant_id,))
                    meta_row = cursor.fetchone()
            if meta_row:
                credentials = json.loads(integration_fernet().decrypt(meta_row[0].encode()).decode())
                token = credentials.get("page_access_token")
                if token:
                    version = os.getenv("META_GRAPH_VERSION", "v27.0").strip()
                    for post_row in post_rows:
                        external_post_id = post_row[7]
                        if post_row[2].lower() != "facebook" or not external_post_id:
                            continue
                        try:
                            metrics = integration_api_json(
                                f"https://graph.facebook.com/{version}/{external_post_id}",
                                params={
                                    "fields": "likes.summary(true),comments.summary(true),shares,created_time,message",
                                },
                                bearer=token,
                            )
                            meta_post_metrics[str(external_post_id)] = {
                                "likes": metrics.get("likes", {}).get("summary", {}).get("total_count", 0),
                                "comments": metrics.get("comments", {}).get("summary", {}).get("total_count", 0),
                                "shares": metrics.get("shares", {}).get("count", 0),
                            }
                        except Exception:
                            app.logger.info("Facebook post metrics unavailable for %s", external_post_id)
        except Exception:
            app.logger.info("Facebook analytics credentials unavailable for tenant %s", tenant_id)
        for row in post_rows:
            metrics = meta_post_metrics.get(str(row[7]), {
                "likes": 0, "comments": 0, "shares": 0,
            }) if row[7] else {"likes": 0, "comments": 0, "shares": 0}
            posts.append({
                "id": row[0], "title": row[1], "platform": row[2],
                "content": row[3],
                "scheduled_at": row[4].isoformat() if row[4] else None,
                "status": row[5],
                "published_at": row[6].isoformat() if row[6] else None,
                "provider_post_id": row[7],
                **metrics,
            })
    return jsonify({"success": True, "summary": {
        "drafts": drafts, "scheduled": scheduled,
        "pending_approval": pending, "published": published,
        "platforms": [{"platform": row[0], "published": row[1], "scheduled": row[2]} for row in platforms],
        "posts": posts,
    }})


@app.route("/api/profile", methods=["PATCH"])
def update_profile():
    user, error = require_active_workspace()
    if error:
        return error
    name = str(get_request_data().get("full_name") or "").strip()
    if not name or len(name) > 150:
        return jsonify({"success": False, "message": "Enter a name up to 150 characters."}), 400
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET full_name = %s, updated_at = NOW() WHERE id = %s", (name, user[0]))
            cursor.execute("""
                INSERT INTO audit_logs (tenant_id, actor_user_id, actor_role, action, resource_type, resource_id, description)
                VALUES (%s, %s, %s, 'profile.updated', 'user', %s, 'Updated profile name')
            """, (user[5], user[0], user[3], str(user[0])))
    return jsonify({"success": True, "full_name": name, "message": "Profile updated."})


@app.route("/api/company/settings", methods=["GET", "PATCH"])
def company_settings():
    user, error = require_active_workspace()
    if error:
        return error
    if user[3] != "tenant_admin":
        return jsonify({"success": False, "message": "CEO permission required."}), 403
    if request.method == "GET":
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT company_name FROM tenants WHERE id = %s", (user[5],))
                tenant = cursor.fetchone()
                cursor.execute("SELECT setting_value FROM tenant_settings WHERE tenant_id = %s AND setting_key = 'company_profile'", (user[5],))
                settings = cursor.fetchone()
        details = settings[0] if settings and settings[0] else {}
        return jsonify({"success": True, "settings": {
            "company_name": tenant[0] if tenant else "",
            "description": details.get("description", ""),
            "website": details.get("website", ""),
        }})

    data = get_request_data()
    company_name = str(data.get("company_name") or "").strip()
    description = str(data.get("description") or "").strip()
    website = str(data.get("website") or "").strip()
    if not company_name or len(company_name) > 200 or len(description) > 2000:
        return jsonify({"success": False, "message": "Enter a company name and description within the allowed length."}), 400
    if website and (len(website) > 500 or not re.fullmatch(r"https?://[^\s]+", website, re.IGNORECASE)):
        return jsonify({"success": False, "message": "Website must begin with http:// or https://."}), 400
    profile = json.dumps({"description": description, "website": website})
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE tenants SET company_name = %s, updated_at = NOW() WHERE id = %s", (company_name, user[5]))
            cursor.execute("""
                INSERT INTO tenant_settings (tenant_id, setting_key, setting_value, updated_by, updated_at)
                VALUES (%s, 'company_profile', %s::jsonb, %s, NOW())
                ON CONFLICT (tenant_id, setting_key) DO UPDATE
                SET setting_value = EXCLUDED.setting_value, updated_by = EXCLUDED.updated_by, updated_at = NOW()
            """, (user[5], profile, user[0]))
            cursor.execute("""
                INSERT INTO audit_logs (tenant_id, actor_user_id, actor_role, action, resource_type, description)
                VALUES (%s, %s, %s, 'company.settings_updated', 'tenant', 'Updated company profile settings')
            """, (user[5], user[0], user[3]))
    return jsonify({"success": True, "message": "Company settings saved."})


@app.route("/api/notifications", methods=["GET"])
def notifications():
    user, error = require_active_workspace()
    if error:
        return error
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT id, title, message, category, is_read, created_at
                FROM notifications
                WHERE user_id = %s
                ORDER BY created_at DESC
                LIMIT 100
            """, (user[0],))
            rows = cursor.fetchall()
    return jsonify({"success": True, "notifications": [{
        "id": row[0], "title": row[1], "message": row[2],
        "category": row[3], "is_read": row[4],
        "created_at": row[5].isoformat()
    } for row in rows]})


# ==================================================
# APPLICATION START
# ==================================================

SCHEDULER_ADVISORY_LOCK_KEY = 8675309
_scheduler_started = False


def publish_scheduled_post(post_id):
    """Publish one due calendar post in its own short transaction."""
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT id, tenant_id, created_by, draft_id, title, platform, content, status
                FROM scheduled_posts WHERE id=%s FOR UPDATE
            """, (post_id,))
            post = cursor.fetchone()
            if not post or post[7] != "scheduled":
                return None
            _post_id, tenant_id, created_by, draft_id, title, platform, content, _status = post
            media_ids = []
            if draft_id:
                cursor.execute("""
                    SELECT asset_id FROM content_draft_media
                    WHERE draft_id=%s AND tenant_id=%s
                    ORDER BY asset_id
                """, (draft_id, tenant_id))
                media_ids = [row[0] for row in cursor.fetchall()]

            provider_post_id = None
            provider_error = None
            fernet = integration_fernet()
            provider_post_id, error_code, error_message = publish_platform_media(
                cursor=cursor,
                platform=platform,
                message=content or title,
                media_ids=media_ids,
                tenant_id=tenant_id,
                user_id=created_by,
                fernet=fernet,
            )
            provider_error = error_message

            if provider_post_id:
                cursor.execute("""
                    UPDATE scheduled_posts
                    SET status='published', published_at=NOW(), external_post_id=%s,
                        error_message=NULL, updated_at=NOW()
                    WHERE id=%s AND tenant_id=%s
                """, (provider_post_id, post_id, tenant_id))
                cursor.execute("""
                    INSERT INTO audit_logs
                        (tenant_id, actor_user_id, actor_role, action,
                         resource_type, resource_id, description)
                    VALUES (%s, %s, 'system', 'social.publish_scheduled',
                            'scheduled_post', %s, 'Published from calendar')
                """, (tenant_id, created_by, str(post_id)))
            else:
                cursor.execute("""
                    UPDATE scheduled_posts
                    SET status='failed', error_message=%s, updated_at=NOW()
                    WHERE id=%s AND tenant_id=%s
                """, (provider_error or "Publishing failed.", post_id, tenant_id))
                cursor.execute("""
                    INSERT INTO notifications
                        (tenant_id, user_id, title, message, category)
                    VALUES (%s, %s, 'Scheduled publish failed', %s, 'publishing')
                """, (tenant_id, created_by,
                      f"{platform}: {provider_error or 'Publishing failed.'}"[:500]))
                cursor.execute("""
                    INSERT INTO audit_logs
                        (tenant_id, actor_user_id, actor_role, action,
                         resource_type, resource_id, description)
                    VALUES (%s, %s, 'system', 'social.publish_scheduled_failed',
                            'scheduled_post', %s, %s)
                """, (tenant_id, created_by, str(post_id),
                      provider_error or "Publishing failed."))
            return {
                "success": bool(provider_post_id),
                "provider_post_id": provider_post_id,
                "error": provider_error,
            }


def publish_due_calendar_posts():
    """Poll due posts with a leader-only advisory lock and short per-post transactions."""
    with get_connection() as lock_connection:
        with lock_connection.cursor() as lock_cursor:
            lock_cursor.execute(
                "SELECT pg_try_advisory_lock(%s)", (SCHEDULER_ADVISORY_LOCK_KEY,)
            )
            if not lock_cursor.fetchone()[0]:
                return
        while True:
            try:
                with get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute("""
                            SELECT id FROM scheduled_posts
                            WHERE status='scheduled' AND scheduled_at <= NOW()
                            ORDER BY scheduled_at ASC LIMIT 50
                        """)
                        due_ids = [row[0] for row in cursor.fetchall()]
                for post_id in due_ids:
                    try:
                        publish_scheduled_post(post_id)
                    except Exception:
                        app.logger.exception("Scheduled publish failed for post %s", post_id)
            except Exception:
                app.logger.exception("Scheduled content publisher encountered an error.")
            threading.Event().wait(30)


def ensure_content_scheduler():
    global _scheduler_started
    if _scheduler_started or app.config.get("TESTING") or os.getenv("APP_DISABLE_SCHEDULER") == "1":
        return
    _scheduler_started = True
    threading.Thread(
        target=publish_due_calendar_posts,
        name="scheduled-content-publisher",
        daemon=True,
    ).start()


@app.before_request
def start_content_scheduler():
    ensure_content_scheduler()


if __name__ == "__main__":
    ensure_content_scheduler()
    socketio.run(
        app,
        host=APP_HOST,
        port=APP_PORT,
        debug=APP_DEBUG,
        allow_unsafe_werkzeug=APP_ENV != "production",
    )
