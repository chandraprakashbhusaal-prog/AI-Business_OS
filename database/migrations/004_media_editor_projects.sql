CREATE TABLE IF NOT EXISTS media_editor_projects (
    id UUID PRIMARY KEY,
    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    created_by BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(200) NOT NULL,
    media_type VARCHAR(10) NOT NULL CHECK (media_type IN ('image', 'video')),
    source_media_id UUID NOT NULL REFERENCES media_assets(id) ON DELETE RESTRICT,
    output_media_id UUID REFERENCES media_assets(id) ON DELETE SET NULL,
    edit_state JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(edit_state) = 'object'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS media_editor_projects_tenant_updated_index
ON media_editor_projects(tenant_id, updated_at DESC);
