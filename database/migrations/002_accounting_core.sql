CREATE TABLE IF NOT EXISTS accounting_accounts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    account_code VARCHAR(20) NOT NULL,
    account_name VARCHAR(120) NOT NULL,
    account_type VARCHAR(20) NOT NULL CHECK (
        account_type IN ('asset', 'liability', 'equity', 'revenue', 'expense')
    ),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, account_code),
    UNIQUE (tenant_id, id)
);

CREATE TABLE IF NOT EXISTS accounting_journal_entries (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    entry_date DATE NOT NULL,
    description VARCHAR(500) NOT NULL,
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, id)
);

CREATE TABLE IF NOT EXISTS accounting_journal_lines (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    journal_entry_id BIGINT NOT NULL,
    account_id BIGINT NOT NULL,
    debit NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (debit >= 0),
    credit NUMERIC(14, 2) NOT NULL DEFAULT 0 CHECK (credit >= 0),
    CHECK ((debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0)),
    FOREIGN KEY (tenant_id, journal_entry_id)
        REFERENCES accounting_journal_entries(tenant_id, id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, account_id)
        REFERENCES accounting_accounts(tenant_id, id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS accounting_entries_tenant_date_index
ON accounting_journal_entries(tenant_id, entry_date, id);

CREATE INDEX IF NOT EXISTS accounting_lines_tenant_account_index
ON accounting_journal_lines(tenant_id, account_id, journal_entry_id);
