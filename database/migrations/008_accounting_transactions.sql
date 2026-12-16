CREATE TABLE IF NOT EXISTS accounting_transactions (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    journal_entry_id BIGINT NOT NULL,
    direction VARCHAR(10) NOT NULL CHECK (direction IN ('money_in', 'money_out', 'transfer')),
    amount NUMERIC(14, 2) NOT NULL CHECK (amount > 0),
    category_code VARCHAR(20),
    payment_method VARCHAR(40),
    counterparty VARCHAR(160),
    notes TEXT,
    receipt_asset_id UUID REFERENCES media_assets(id) ON DELETE SET NULL,
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, journal_entry_id)
        REFERENCES accounting_journal_entries(tenant_id, id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS accounting_transactions_tenant_created_index
    ON accounting_transactions(tenant_id, created_at DESC);

INSERT INTO accounting_accounts
    (tenant_id, account_code, account_name, account_type)
SELECT id, '1010', 'Bank', 'asset'
FROM tenants
ON CONFLICT (tenant_id, account_code) DO NOTHING;

ALTER TABLE employee_content_permissions
    ALTER COLUMN require_approval SET DEFAULT FALSE;

UPDATE employee_content_permissions
SET require_approval=FALSE
WHERE can_publish=TRUE;
