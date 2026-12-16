-- Remove exclusively LinkedIn-related records and update provider constraint.
DELETE FROM provider_connections WHERE provider = 'linkedin';
DELETE FROM social_accounts WHERE platform = 'linkedin';

ALTER TABLE provider_connections DROP CONSTRAINT IF EXISTS provider_connections_provider_check;
ALTER TABLE provider_connections ADD CONSTRAINT provider_connections_provider_check
    CHECK (provider IN ('google', 'meta', 'instagram', 'tiktok'));
