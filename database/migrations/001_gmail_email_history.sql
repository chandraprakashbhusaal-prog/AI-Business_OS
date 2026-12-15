CREATE TABLE IF NOT EXISTS gmail_email_history (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    created_by BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    sender_identity TEXT NOT NULL,
    sender_email VARCHAR(254),
    recipient_email VARCHAR(254),
    subject VARCHAR(250) NOT NULL DEFAULT '',
    body_text TEXT NOT NULL DEFAULT '',
    status VARCHAR(16) NOT NULL DEFAULT 'DRAFT'
        CHECK (status IN ('DRAFT', 'QUEUED', 'SENDING', 'SENT', 'FAILED')),
    idempotency_key VARCHAR(80),
    provider_message_id VARCHAR(255),
    failure_code VARCHAR(80),
    sent_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS gmail_email_history_tenant_index
ON gmail_email_history(tenant_id, created_at DESC);
