-- ADR-0015: Remove B2B schema (price_tiers, B2B user fields/roles) for consumer-only store

DROP TABLE IF EXISTS price_tiers CASCADE;

DELETE FROM users WHERE email = 'retailer@solara.example';

UPDATE users
SET role = 'consumer'
WHERE role::text IN ('retailer', 'distributor');

ALTER TABLE users
  DROP COLUMN IF EXISTS business_name,
  DROP COLUMN IF EXISTS gstin,
  DROP COLUMN IF EXISTS b2b_status;

ALTER TABLE users ALTER COLUMN role DROP DEFAULT;
ALTER TABLE users ALTER COLUMN role TYPE text USING role::text;
DROP TYPE IF EXISTS user_role;
CREATE TYPE user_role AS ENUM ('consumer', 'admin');
ALTER TABLE users ALTER COLUMN role TYPE user_role USING role::user_role;
ALTER TABLE users ALTER COLUMN role SET DEFAULT 'consumer';

DROP TYPE IF EXISTS b2b_status;

UPDATE product_variants
SET label = '24 × 250 ml Party Case'
WHERE sku = 'SOL-COL-250-24';
