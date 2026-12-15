
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv


# ==========================================================
# 1. DATABASE CONFIGURATION
# ==========================================================

BASE_DIR = Path(__file__).resolve().parent
MIGRATIONS_DIR = BASE_DIR.parent / "database" / "migrations"

load_dotenv(BASE_DIR / ".env")


def get_connection():
    """
    Connect to the central platform database.

    Tenant databases will be provisioned separately by the
    Super Admin in a later backend implementation.
    """

    required_variables = [
        "DB_HOST",
        "DB_PORT",
        "DB_NAME",
        "DB_USER",
        "DB_PASSWORD",
    ]

    missing = [
        variable
        for variable in required_variables
        if not os.getenv(variable)
    ]

    if missing:
        raise RuntimeError(
            "Missing database configuration: "
            + ", ".join(missing)
        )

    return psycopg.connect(
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT"),
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        sslmode=os.getenv(
            "DB_SSLMODE",
            "require" if os.getenv("APP_ENV", "development").lower() == "production" else "prefer",
        ),
    )


def apply_schema_migrations(cursor):
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version VARCHAR(32) PRIMARY KEY,
            migration_name VARCHAR(200) NOT NULL,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    cursor.execute("SELECT version FROM schema_migrations")
    applied_versions = {row[0] for row in cursor.fetchall()}

    for migration_path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        version, separator, name = migration_path.stem.partition("_")
        if not separator or not version.isdigit() or not name:
            raise RuntimeError(f"Invalid database migration filename: {migration_path.name}")
        if version in applied_versions:
            continue

        statements = [
            statement.strip()
            for statement in migration_path.read_text(encoding="utf-8").split(";")
            if statement.strip()
        ]
        if not statements:
            raise RuntimeError(f"Database migration is empty: {migration_path.name}")
        for statement in statements:
            cursor.execute(statement)
        cursor.execute("""
            INSERT INTO schema_migrations (version, migration_name)
            VALUES (%s, %s)
        """, (version, name.replace("_", " ")))
        applied_versions.add(version)


# ==========================================================
# 2. CENTRAL DATABASE INITIALIZATION
# ==========================================================

def initialize_database():

    with get_connection() as connection:

        with connection.cursor() as cursor:

            # --------------------------------------------------
            # 2.1 TENANTS
            # --------------------------------------------------

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS tenants (

                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

                    company_name VARCHAR(200) NOT NULL,

                    company_slug VARCHAR(220) UNIQUE NOT NULL,

                    database_name VARCHAR(63) UNIQUE NOT NULL,

                    status VARCHAR(30) NOT NULL DEFAULT 'provisioning'
                        CHECK (
                            status IN (
                                'provisioning',
                                'active',
                                'suspended',
                                'disabled'
                            )
                        ),

                    database_status VARCHAR(30) NOT NULL
                        DEFAULT 'not_created',

                    database_created_at TIMESTAMPTZ,

                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()

                )
            """)

            # Safe upgrades for an existing tenants table.

            cursor.execute("""
                ALTER TABLE tenants
                ADD COLUMN IF NOT EXISTS database_status
                VARCHAR(30) NOT NULL DEFAULT 'not_created'
            """)

            cursor.execute("""
                ALTER TABLE tenants
                ADD COLUMN IF NOT EXISTS database_created_at
                TIMESTAMPTZ
            """)

            cursor.execute("""
                ALTER TABLE tenants
                ADD COLUMN IF NOT EXISTS updated_at
                TIMESTAMPTZ NOT NULL DEFAULT NOW()
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS tenants_status_index
                ON tenants(status)
            """)

            # --------------------------------------------------
            # 2.2 CENTRAL USERS
            # --------------------------------------------------

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS users (

                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

                    full_name VARCHAR(150) NOT NULL,

                    email VARCHAR(255) UNIQUE NOT NULL,

                    password_hash TEXT NOT NULL,

                    email_verified_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()

                )
            """)

            # Add fields without deleting existing user records.

            cursor.execute("""
                ALTER TABLE users
                ADD COLUMN IF NOT EXISTS role VARCHAR(30)
                NOT NULL DEFAULT 'employee'
            """)

            cursor.execute("""
                ALTER TABLE users
                ADD COLUMN IF NOT EXISTS account_status VARCHAR(30)
                NOT NULL DEFAULT 'active'
            """)

            cursor.execute("""
                ALTER TABLE users
                ADD COLUMN IF NOT EXISTS tenant_id BIGINT
                REFERENCES tenants(id) ON DELETE RESTRICT
            """)

            cursor.execute("""
                ALTER TABLE users
                ADD COLUMN IF NOT EXISTS requested_company_name
                VARCHAR(200)
            """)

            cursor.execute("""
                ALTER TABLE users
                ADD COLUMN IF NOT EXISTS approved_by BIGINT
                REFERENCES users(id) ON DELETE SET NULL
            """)

            cursor.execute("""
                ALTER TABLE users
                ADD COLUMN IF NOT EXISTS approved_at TIMESTAMPTZ
            """)

            cursor.execute("""
                ALTER TABLE users
                ADD COLUMN IF NOT EXISTS updated_at
                TIMESTAMPTZ NOT NULL DEFAULT NOW()
            """)

            cursor.execute("""
                ALTER TABLE users
                ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ
            """)

            cursor.execute("""
                ALTER TABLE users
                ADD COLUMN IF NOT EXISTS session_version INTEGER NOT NULL DEFAULT 0
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS users_tenant_id_index
                ON users(tenant_id)
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS users_role_index
                ON users(role)
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS users_account_status_index
                ON users(account_status)
            """)

            # Validate user roles and account statuses.

            cursor.execute("""
                DO $$
                BEGIN

                    IF NOT EXISTS (
                        SELECT 1
                        FROM pg_constraint
                        WHERE conname = 'users_role_check'
                    ) THEN

                        ALTER TABLE users
                        ADD CONSTRAINT users_role_check
                        CHECK (
                            role IN (
                                'super_admin',
                                'tenant_admin',
                                'employee'
                            )
                        );

                    END IF;

                    IF NOT EXISTS (
                        SELECT 1
                        FROM pg_constraint
                        WHERE conname = 'users_account_status_check'
                    ) THEN

                        ALTER TABLE users
                        ADD CONSTRAINT users_account_status_check
                        CHECK (
                            account_status IN (
                                'pending_verification',
                                'pending_approval',
                                'active',
                                'rejected',
                                'suspended'
                            )
                        );

                    END IF;

                END
                $$;
            """)

            # Enforce at most one Super Admin account.

            cursor.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS
                one_platform_super_admin
                ON users(role)
                WHERE role = 'super_admin'
            """)

            # --------------------------------------------------
            # 2.3 PENDING REGISTRATIONS
            # --------------------------------------------------

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS pending_users (

                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

                    full_name VARCHAR(150) NOT NULL,

                    email VARCHAR(255) UNIQUE NOT NULL,

                    password_hash TEXT NOT NULL,

                    otp_hash TEXT NOT NULL,

                    expires_at TIMESTAMPTZ NOT NULL,

                    attempts INTEGER NOT NULL DEFAULT 0,

                    last_sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()

                )
            """)

            cursor.execute("""
                ALTER TABLE pending_users
                ADD COLUMN IF NOT EXISTS company_name VARCHAR(200)
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS pending_users_expiry_index
                ON pending_users(expires_at)
            """)

            # --------------------------------------------------
            # 2.4 COMPANY APPROVAL REQUESTS
            # --------------------------------------------------

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS approval_requests (

                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

                    user_id BIGINT NOT NULL
                        REFERENCES users(id) ON DELETE CASCADE,

                    requested_company_name VARCHAR(200) NOT NULL,

                    tenant_id BIGINT
                        REFERENCES tenants(id) ON DELETE RESTRICT,

                    request_type VARCHAR(30) NOT NULL
                        CHECK (
                            request_type IN (
                                'existing_company',
                                'new_company'
                            )
                        ),

                    status VARCHAR(30) NOT NULL DEFAULT 'pending'
                        CHECK (
                            status IN (
                                'pending',
                                'approved',
                                'rejected'
                            )
                        ),

                    reviewed_by BIGINT
                        REFERENCES users(id) ON DELETE SET NULL,

                    reviewed_at TIMESTAMPTZ,

                    review_note TEXT,

                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()

                )
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS
                approval_requests_status_index
                ON approval_requests(status)
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS
                approval_requests_tenant_index
                ON approval_requests(tenant_id)
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS
                approval_requests_user_index
                ON approval_requests(user_id)
            """)

            cursor.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS
                one_pending_approval_per_user
                ON approval_requests(user_id)
                WHERE status = 'pending'
            """)

            # --------------------------------------------------
            # 2.5 OTP VERIFICATION HISTORY
            # --------------------------------------------------

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS otp_attempts (

                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

                    email VARCHAR(255) NOT NULL,

                    successful BOOLEAN NOT NULL,

                    attempted_at TIMESTAMPTZ NOT NULL DEFAULT NOW()

                )
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS otp_attempts_email_index
                ON otp_attempts(email)
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS otp_attempts_date_index
                ON otp_attempts(attempted_at)
            """)

            # --------------------------------------------------
            # 2.6 PASSWORD RESET OTP
            # --------------------------------------------------

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS password_reset_otps (

                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

                    email VARCHAR(255) UNIQUE NOT NULL,

                    otp_hash TEXT NOT NULL,

                    expires_at TIMESTAMPTZ NOT NULL,

                    attempts INTEGER NOT NULL DEFAULT 0,

                    last_sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()

                )
            """)

            # --------------------------------------------------
            # 2.7 PLATFORM FEATURE REGISTRY
            # --------------------------------------------------

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS platform_features (

                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

                    feature_key VARCHAR(100) UNIQUE NOT NULL,

                    feature_name VARCHAR(150) NOT NULL,

                    description TEXT,

                    enabled BOOLEAN NOT NULL DEFAULT TRUE,

                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()

                )
            """)
            cursor.execute("""
                INSERT INTO platform_features (feature_key, feature_name, description)
                VALUES ('gmail', 'Company email', 'Compose and send email using the company Gmail connection')
                ON CONFLICT (feature_key) DO NOTHING
            """)

            # --------------------------------------------------
            # 2.8 TENANT FEATURE ACCESS
            # --------------------------------------------------

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS tenant_features (

                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

                    tenant_id BIGINT NOT NULL
                        REFERENCES tenants(id) ON DELETE CASCADE,

                    feature_id BIGINT NOT NULL
                        REFERENCES platform_features(id) ON DELETE RESTRICT,

                    enabled BOOLEAN NOT NULL DEFAULT TRUE,

                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

                    UNIQUE (tenant_id, feature_id)

                )
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS
                tenant_features_tenant_index
                ON tenant_features(tenant_id)
            """)

            # --------------------------------------------------
            # 2.9 TENANT-SPECIFIC USER PERMISSIONS
            # --------------------------------------------------

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS user_feature_permissions (

                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

                    user_id BIGINT NOT NULL
                        REFERENCES users(id) ON DELETE CASCADE,

                    tenant_id BIGINT NOT NULL
                        REFERENCES tenants(id) ON DELETE CASCADE,

                    feature_id BIGINT NOT NULL
                        REFERENCES platform_features(id) ON DELETE RESTRICT,

                    can_view BOOLEAN NOT NULL DEFAULT TRUE,

                    can_create BOOLEAN NOT NULL DEFAULT FALSE,

                    can_edit BOOLEAN NOT NULL DEFAULT FALSE,

                    can_delete BOOLEAN NOT NULL DEFAULT FALSE,

                    can_approve BOOLEAN NOT NULL DEFAULT FALSE,

                    updated_by BIGINT
                        REFERENCES users(id) ON DELETE SET NULL,

                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

                    UNIQUE (user_id, tenant_id, feature_id)

                )
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS
                user_permissions_user_index
                ON user_feature_permissions(user_id)
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS
                user_permissions_tenant_index
                ON user_feature_permissions(tenant_id)
            """)

            # --------------------------------------------------
            # 2.10 SUBSCRIPTION PLANS
            # --------------------------------------------------

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS subscription_plans (

                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

                    plan_key VARCHAR(80) UNIQUE NOT NULL,

                    plan_name VARCHAR(120) NOT NULL,

                    description TEXT,

                    price NUMERIC(12, 2) NOT NULL DEFAULT 0
                        CHECK (price >= 0),

                    billing_cycle VARCHAR(30) NOT NULL DEFAULT 'monthly'
                        CHECK (
                            billing_cycle IN (
                                'monthly',
                                'yearly',
                                'one_time'
                            )
                        ),

                    max_users INTEGER
                        CHECK (max_users IS NULL OR max_users >= 0),

                    enabled BOOLEAN NOT NULL DEFAULT TRUE,

                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()

                )
            """)

            # --------------------------------------------------
            # 2.11 TENANT SUBSCRIPTIONS
            # --------------------------------------------------

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS tenant_subscriptions (

                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

                    tenant_id BIGINT NOT NULL
                        REFERENCES tenants(id) ON DELETE RESTRICT,

                    plan_id BIGINT NOT NULL
                        REFERENCES subscription_plans(id) ON DELETE RESTRICT,

                    status VARCHAR(30) NOT NULL DEFAULT 'trial'
                        CHECK (
                            status IN (
                                'trial',
                                'active',
                                'past_due',
                                'cancelled',
                                'expired',
                                'suspended'
                            )
                        ),

                    starts_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

                    ends_at TIMESTAMPTZ,

                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()

                )
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS
                tenant_subscriptions_tenant_index
                ON tenant_subscriptions(tenant_id)
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS
                tenant_subscriptions_status_index
                ON tenant_subscriptions(status)
            """)

            # --------------------------------------------------
            # 2.12 GLOBAL PLATFORM SETTINGS
            # --------------------------------------------------

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS platform_settings (

                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

                    setting_key VARCHAR(120) UNIQUE NOT NULL,

                    setting_value JSONB NOT NULL DEFAULT '{}'::jsonb,

                    description TEXT,

                    updated_by BIGINT
                        REFERENCES users(id) ON DELETE SET NULL,

                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()

                )
            """)

            # --------------------------------------------------
            # 2.13 COMPANY SETTINGS
            # --------------------------------------------------

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS tenant_settings (

                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

                    tenant_id BIGINT NOT NULL
                        REFERENCES tenants(id) ON DELETE CASCADE,

                    setting_key VARCHAR(120) NOT NULL,

                    setting_value JSONB NOT NULL DEFAULT '{}'::jsonb,

                    updated_by BIGINT
                        REFERENCES users(id) ON DELETE SET NULL,

                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

                    UNIQUE (tenant_id, setting_key)

                )
            """)

            # --------------------------------------------------
            # 2.14 PLATFORM AUDIT LOGS
            # --------------------------------------------------

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS audit_logs (

                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

                    tenant_id BIGINT
                        REFERENCES tenants(id) ON DELETE RESTRICT,

                    actor_user_id BIGINT
                        REFERENCES users(id) ON DELETE SET NULL,

                    actor_role VARCHAR(30),

                    action VARCHAR(120) NOT NULL,

                    resource_type VARCHAR(100),

                    resource_id VARCHAR(120),

                    description TEXT,

                    changes JSONB NOT NULL DEFAULT '{}'::jsonb,

                    ip_address INET,

                    user_agent TEXT,

                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()

                )
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS audit_logs_tenant_index
                ON audit_logs(tenant_id)
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS audit_logs_actor_index
                ON audit_logs(actor_user_id)
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS audit_logs_action_index
                ON audit_logs(action)
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS audit_logs_created_index
                ON audit_logs(created_at DESC)
            """)

            # --------------------------------------------------
            # 2.15 SECURITY EVENTS
            # --------------------------------------------------

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS security_events (

                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

                    tenant_id BIGINT
                        REFERENCES tenants(id) ON DELETE RESTRICT,

                    user_id BIGINT
                        REFERENCES users(id) ON DELETE SET NULL,

                    event_type VARCHAR(100) NOT NULL,

                    severity VARCHAR(20) NOT NULL DEFAULT 'info'
                        CHECK (
                            severity IN (
                                'info',
                                'low',
                                'medium',
                                'high',
                                'critical'
                            )
                        ),

                    description TEXT NOT NULL,

                    ip_address INET,

                    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,

                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()

                )
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS
                security_events_tenant_index
                ON security_events(tenant_id)
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS
                security_events_severity_index
                ON security_events(severity)
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS
                security_events_created_index
                ON security_events(created_at DESC)
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS login_attempts (
                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    identity_hash CHAR(64) NOT NULL,
                    remote_ip INET,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS login_attempts_identity_time_index
                ON login_attempts(identity_hash, created_at DESC)
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS login_attempts_ip_time_index
                ON login_attempts(remote_ip, created_at DESC)
            """)

            # --------------------------------------------------
            # 2.16 CORE APPLICATION WORKFLOWS
            # --------------------------------------------------

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS employees (
                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
                    user_id BIGINT UNIQUE REFERENCES users(id) ON DELETE SET NULL,
                    employee_code VARCHAR(50),
                    full_name VARCHAR(150) NOT NULL,
                    email VARCHAR(255) NOT NULL,
                    phone VARCHAR(40),
                    position VARCHAR(100) NOT NULL,
                    department VARCHAR(100) NOT NULL,
                    employment_type VARCHAR(30) NOT NULL DEFAULT 'full_time'
                        CHECK (employment_type IN ('full_time', 'part_time', 'contract', 'intern')),
                    joining_date DATE,
                    status VARCHAR(20) NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active', 'inactive')),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE (tenant_id, email),
                    UNIQUE (tenant_id, employee_code)
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS employees_tenant_status_index
                ON employees(tenant_id, status, full_name)
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS campaigns (
                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
                    created_by BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                    name VARCHAR(200) NOT NULL,
                    objective TEXT NOT NULL,
                    start_date DATE NOT NULL,
                    end_date DATE NOT NULL,
                    status VARCHAR(20) NOT NULL DEFAULT 'planned'
                        CHECK (status IN ('planned', 'active', 'completed', 'cancelled')),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    CHECK (end_date >= start_date)
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS campaigns_tenant_date_index
                ON campaigns(tenant_id, start_date, end_date)
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS employee_tasks (
                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
                    assigned_to BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                    created_by BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
                    title VARCHAR(200) NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    due_date DATE,
                    status VARCHAR(20) NOT NULL DEFAULT 'todo'
                        CHECK (status IN ('todo', 'in_progress', 'completed', 'cancelled')),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS employee_tasks_assignee_index
                ON employee_tasks(tenant_id, assigned_to, status, due_date)
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS conversations (
                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    tenant_id BIGINT REFERENCES tenants(id) ON DELETE CASCADE,
                    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    title VARCHAR(120) NOT NULL DEFAULT 'New conversation',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS conversations_owner_index
                ON conversations(tenant_id, user_id, updated_at DESC)
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    conversation_id BIGINT NOT NULL
                        REFERENCES conversations(id) ON DELETE CASCADE,
                    tenant_id BIGINT REFERENCES tenants(id) ON DELETE CASCADE,
                    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    sender VARCHAR(20) NOT NULL CHECK (sender IN ('user', 'assistant', 'system')),
                    content TEXT NOT NULL,
                    intent VARCHAR(100),
                    confidence NUMERIC(5,2),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS messages_conversation_index
                ON messages(conversation_id, created_at)
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS content_drafts (
                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
                    created_by BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    title VARCHAR(200) NOT NULL,
                    content_type VARCHAR(100) NOT NULL,
                    platform VARCHAR(30) NOT NULL,
                    content TEXT NOT NULL,
                    status VARCHAR(30) NOT NULL DEFAULT 'draft'
                        CHECK (status IN ('draft', 'pending_approval', 'approved', 'rejected', 'scheduled', 'published', 'failed')),
                    rejection_reason TEXT,
                    reviewed_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
                    reviewed_at TIMESTAMPTZ,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS media_assets (
                    id UUID PRIMARY KEY,
                    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
                    uploaded_by BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    storage_name VARCHAR(80) NOT NULL UNIQUE,
                    original_name VARCHAR(255) NOT NULL,
                    mime_type VARCHAR(100) NOT NULL,
                    file_size BIGINT NOT NULL CHECK (file_size > 0),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS media_assets_tenant_created_index
                ON media_assets(tenant_id, created_at DESC)
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS content_draft_media (
                    draft_id BIGINT NOT NULL REFERENCES content_drafts(id) ON DELETE CASCADE,
                    asset_id UUID NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
                    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
                    PRIMARY KEY (draft_id, asset_id)
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS content_drafts_tenant_status_index
                ON content_drafts(tenant_id, status, updated_at DESC)
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS scheduled_posts (
                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
                    created_by BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    draft_id BIGINT REFERENCES content_drafts(id) ON DELETE SET NULL,
                    title VARCHAR(200) NOT NULL,
                    platform VARCHAR(30) NOT NULL,
                    content TEXT,
                    scheduled_at TIMESTAMPTZ NOT NULL,
                    status VARCHAR(30) NOT NULL DEFAULT 'scheduled'
                        CHECK (status IN ('draft', 'pending_approval', 'scheduled', 'published', 'failed', 'cancelled')),
                    published_at TIMESTAMPTZ,
                    external_post_id VARCHAR(255),
                    error_message TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS scheduled_posts_calendar_index
                ON scheduled_posts(tenant_id, scheduled_at)
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS social_accounts (
                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
                    platform VARCHAR(30) NOT NULL,
                    account_name VARCHAR(200),
                    status VARCHAR(30) NOT NULL DEFAULT 'disconnected'
                        CHECK (status IN ('connected', 'disconnected', 'expired', 'error')),
                    external_account_id VARCHAR(255),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE (tenant_id, platform, external_account_id)
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS provider_connections (
                    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
                    provider VARCHAR(30) NOT NULL CHECK (provider IN ('google', 'meta', 'instagram', 'linkedin', 'tiktok')),
                    external_account_id VARCHAR(255) NOT NULL,
                    account_name VARCHAR(255),
                    credentials_ciphertext TEXT NOT NULL,
                    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                    connected_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
                    expires_at TIMESTAMPTZ,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (tenant_id, provider, external_account_id)
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS gmail_message_records (
                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
                    provider_message_id VARCHAR(255) NOT NULL,
                    thread_id VARCHAR(255),
                    direction VARCHAR(12) NOT NULL CHECK (direction IN ('inbound','outbound')),
                    sender_email VARCHAR(254), recipient_email VARCHAR(254),
                    subject TEXT NOT NULL DEFAULT '', body_text TEXT NOT NULL DEFAULT '',
                    message_date TIMESTAMPTZ, synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE (tenant_id, provider_message_id)
                )
            """)
            # Expand providers for OAuth integrations added after the original schema.
            cursor.execute("ALTER TABLE provider_connections DROP CONSTRAINT IF EXISTS provider_connections_provider_check")
            cursor.execute("""
                ALTER TABLE provider_connections ADD CONSTRAINT provider_connections_provider_check
                CHECK (provider IN ('google', 'meta', 'instagram', 'linkedin', 'tiktok'))
            """)
            # Do not report legacy or manually-created Instagram rows as
            # connected without a saved Instagram Login provider connection.
            cursor.execute("""
                UPDATE social_accounts AS sa
                SET status = 'disconnected', updated_at = NOW()
                WHERE sa.platform = 'instagram' AND sa.status = 'connected'
                  AND NOT EXISTS (
                      SELECT 1 FROM provider_connections AS ig
                      WHERE ig.tenant_id = sa.tenant_id AND ig.provider = 'instagram'
                        AND ig.external_account_id = sa.external_account_id
                  )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS provider_connections_provider_index
                ON provider_connections(tenant_id, provider, updated_at DESC)
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS notifications (
                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    tenant_id BIGINT REFERENCES tenants(id) ON DELETE CASCADE,
                    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    title VARCHAR(160) NOT NULL,
                    message TEXT NOT NULL,
                    category VARCHAR(50) NOT NULL DEFAULT 'general',
                    is_read BOOLEAN NOT NULL DEFAULT FALSE,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS notifications_user_index
                ON notifications(user_id, is_read, created_at DESC)
            """)

            # --------------------------------------------------
            # 2.16 APPEND-ONLY AUDIT PROTECTION
            # --------------------------------------------------

            # Application code should only INSERT audit records.
            # This trigger also prevents accidental UPDATE/DELETE.

            cursor.execute("""
                CREATE OR REPLACE FUNCTION prevent_audit_log_changes()
                RETURNS TRIGGER AS $$
                BEGIN
                    RAISE EXCEPTION
                        'Audit and security records cannot be modified or deleted';
                END;
                $$ LANGUAGE plpgsql;
            """)

            cursor.execute("""
                DO $$
                BEGIN

                    IF NOT EXISTS (
                        SELECT 1
                        FROM pg_trigger
                        WHERE tgname = 'audit_logs_append_only'
                    ) THEN

                        CREATE TRIGGER audit_logs_append_only
                        BEFORE UPDATE OR DELETE ON audit_logs
                        FOR EACH ROW
                        EXECUTE FUNCTION prevent_audit_log_changes();

                    END IF;

                    IF NOT EXISTS (
                        SELECT 1
                        FROM pg_trigger
                        WHERE tgname = 'security_events_append_only'
                    ) THEN

                        CREATE TRIGGER security_events_append_only
                        BEFORE UPDATE OR DELETE ON security_events
                        FOR EACH ROW
                        EXECUTE FUNCTION prevent_audit_log_changes();

                    END IF;

                END
                $$;
            """)

            # --------------------------------------------------
            # 2.17 DEFAULT PLATFORM FEATURES
            # --------------------------------------------------

            default_features = [

                (
                    "ai_assistant",
                    "AI Assistant",
                    "Business AI conversation workspace"
                ),

                (
                    "content_studio",
                    "Content Studio",
                    "Create and manage business content"
                ),

                (
                    "content_calendar",
                    "Content Calendar",
                    "Plan and organize content schedules"
                ),

                (
                    "social_accounts",
                    "Social Accounts",
                    "Connect business social media accounts"
                ),

                (
                    "analytics",
                    "Analytics",
                    "View business and social analytics"
                ),

                (
                    "growth_advisor",
                    "AI Growth Advisor",
                    "Business growth recommendations"
                ),

                (
                    "security_center",
                    "Security Center",
                    "Workspace security monitoring"
                ),

                (
                    "cv_screening",
                    "CV Screening",
                    "Review and screen job applications"
                ),

                (
                    "job_management",
                    "Job Management",
                    "Create and manage job vacancies"
                ),

                (
                    "email_assistant",
                    "Email Assistant",
                    "Assist with business email workflows"
                ),

            ]

            cursor.executemany("""
                INSERT INTO platform_features (
                    feature_key,
                    feature_name,
                    description
                )
                VALUES (%s, %s, %s)
                ON CONFLICT (feature_key) DO NOTHING
            """, default_features)

            # --------------------------------------------------
            # 2.18 DEFAULT SUBSCRIPTION PLANS
            # --------------------------------------------------

            default_plans = [

                (
                    "free",
                    "Free",
                    "Basic workspace access",
                    0,
                    "monthly",
                    3
                ),

                (
                    "starter",
                    "Starter",
                    "For small businesses",
                    0,
                    "monthly",
                    10
                ),

                (
                    "professional",
                    "Professional",
                    "For growing businesses",
                    0,
                    "monthly",
                    25
                ),

                (
                    "enterprise",
                    "Enterprise",
                    "For larger organizations",
                    0,
                    "monthly",
                    None
                ),

            ]

            cursor.executemany("""
                INSERT INTO subscription_plans (
                    plan_key,
                    plan_name,
                    description,
                    price,
                    billing_cycle,
                    max_users
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (plan_key) DO NOTHING
            """, default_plans)

            apply_schema_migrations(cursor)

        # The connection context commits when no exception occurs.

    print(
        "Central platform database initialized successfully."
    )


# ==========================================================
# 3. DATABASE INITIALIZATION ENTRY POINT
# ==========================================================

if __name__ == "__main__":

    initialize_database()
