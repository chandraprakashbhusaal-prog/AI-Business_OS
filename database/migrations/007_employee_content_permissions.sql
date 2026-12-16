-- Per-employee content creation, editing, publishing, approval and social account assignment.
CREATE TABLE IF NOT EXISTS employee_content_permissions (
    employee_id BIGINT PRIMARY KEY REFERENCES employees(id) ON DELETE CASCADE,
    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    can_create_content BOOLEAN NOT NULL DEFAULT TRUE,
    can_edit_drafts BOOLEAN NOT NULL DEFAULT TRUE,
    can_publish BOOLEAN NOT NULL DEFAULT TRUE,
    require_approval BOOLEAN NOT NULL DEFAULT FALSE,
    can_approve_content BOOLEAN NOT NULL DEFAULT FALSE,
    assigned_social_accounts JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS employee_content_permissions_tenant_index
    ON employee_content_permissions (tenant_id);

-- Give every existing employee an explicit, editable permission row.
INSERT INTO employee_content_permissions (
    employee_id, tenant_id, can_create_content, can_edit_drafts,
    can_publish, require_approval, can_approve_content, assigned_social_accounts
)
SELECT e.id, e.tenant_id, TRUE, TRUE, TRUE, FALSE,
       (e.position ILIKE '%manager%'),
       '[]'::jsonb
FROM employees e
ON CONFLICT (employee_id) DO NOTHING;

-- Track partially published drafts so the UI can show per-platform outcomes.
ALTER TABLE content_drafts DROP CONSTRAINT IF EXISTS content_drafts_status_check;
ALTER TABLE content_drafts ADD CONSTRAINT content_drafts_status_check
    CHECK (status IN ('draft', 'pending_approval', 'approved', 'rejected',
                     'scheduled', 'published', 'partially_published', 'failed'));