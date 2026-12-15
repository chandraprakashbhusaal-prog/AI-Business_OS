ALTER TABLE gmail_email_history
    ADD COLUMN IF NOT EXISTS employee_recipient_ids JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(employee_recipient_ids) = 'array');

ALTER TABLE gmail_email_history
    ADD COLUMN IF NOT EXISTS bcc_recipient_emails JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(bcc_recipient_emails) = 'array');
