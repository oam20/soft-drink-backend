-- Phase 3 Core Schema for Supabase PostgreSQL (SOLARA Soft-Drink Platform)
-- Aligned with soft-drink-docs/database-design.md

CREATE EXTENSION IF NOT EXISTS citext;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

DO $$ BEGIN
  CREATE TYPE user_role          AS ENUM ('consumer', 'retailer', 'distributor', 'admin');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
  CREATE TYPE b2b_status         AS ENUM ('none', 'pending', 'approved', 'rejected');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
  CREATE TYPE auth_token_purpose AS ENUM ('email_otp', 'password_reset', 'email_verify');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
  CREATE TYPE product_status     AS ENUM ('draft', 'active', 'archived');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
  CREATE TYPE media_kind         AS ENUM ('image', 'video');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
  CREATE TYPE reservation_status AS ENUM ('active', 'committed', 'released', 'expired');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
  CREATE TYPE stock_reason       AS ENUM ('initial', 'purchase', 'sale', 'adjustment', 'return', 'damage');
EXCEPTION WHEN duplicate_object THEN null; END $$;

CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
BEGIN
  NEW.updated_at := now();
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TABLE IF NOT EXISTS settings (
  key         text PRIMARY KEY,
  value       jsonb NOT NULL,
  description text,
  updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS users (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email             citext NOT NULL UNIQUE,
  email_verified_at timestamptz,
  phone             text CHECK (phone ~ '^[6-9][0-9]{9}$'),
  password_hash     text,
  full_name         text NOT NULL,
  role              user_role NOT NULL DEFAULT 'consumer',
  is_active         boolean NOT NULL DEFAULT true,
  business_name     text,
  gstin             text CHECK (gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'),
  b2b_status        b2b_status NOT NULL DEFAULT 'none',
  last_login_at     timestamptz,
  created_at        timestamptz NOT NULL DEFAULT now(),
  updated_at        timestamptz NOT NULL DEFAULT now(),
  deleted_at        timestamptz
);

CREATE TABLE IF NOT EXISTS sessions (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id             uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash          bytea NOT NULL UNIQUE,
  created_at          timestamptz NOT NULL DEFAULT now(),
  last_seen_at        timestamptz NOT NULL DEFAULT now(),
  expires_at          timestamptz NOT NULL,
  absolute_expires_at timestamptz NOT NULL,
  revoked_at          timestamptz,
  ip                  text,
  user_agent          text
);

CREATE TABLE IF NOT EXISTS auth_tokens (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id    uuid REFERENCES users(id) ON DELETE CASCADE,
  email      citext NOT NULL,
  purpose    auth_token_purpose NOT NULL,
  token_hash bytea NOT NULL,
  attempts   smallint NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  expires_at timestamptz NOT NULL,
  used_at    timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS addresses (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id    uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  label      text,
  full_name  text NOT NULL,
  phone      text NOT NULL CHECK (phone ~ '^[6-9][0-9]{9}$'),
  line1      text NOT NULL,
  line2      text,
  landmark   text,
  city       text NOT NULL,
  state      text NOT NULL,
  state_code char(2) NOT NULL,
  pincode    char(6) NOT NULL CHECK (pincode ~ '^[1-9][0-9]{5}$'),
  is_default boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS products (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  slug            text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'),
  name            text NOT NULL,
  tagline         text,
  description     text,
  ingredients     text,
  nutrition       jsonb,
  hsn_code        text NOT NULL CHECK (hsn_code ~ '^[0-9]{4,8}$'),
  gst_rate_bps    integer NOT NULL CHECK (gst_rate_bps BETWEEN 0 AND 10000),
  cess_rate_bps   integer NOT NULL DEFAULT 0 CHECK (cess_rate_bps BETWEEN 0 AND 10000),
  status          product_status NOT NULL DEFAULT 'draft',
  theme_color     text,
  sort_order      integer NOT NULL DEFAULT 0,
  seo_title       text,
  seo_description text,
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS product_variants (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  product_id          uuid NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
  sku                 text NOT NULL UNIQUE,
  label               text NOT NULL,
  size_ml             integer NOT NULL CHECK (size_ml > 0),
  pack_qty            integer NOT NULL DEFAULT 1 CHECK (pack_qty > 0),
  mrp_paise           integer NOT NULL CHECK (mrp_paise > 0),
  price_paise         integer NOT NULL CHECK (price_paise > 0),
  stock_on_hand       integer NOT NULL DEFAULT 0 CHECK (stock_on_hand >= 0),
  low_stock_threshold integer NOT NULL DEFAULT 10 CHECK (low_stock_threshold >= 0),
  weight_g            integer CHECK (weight_g > 0),
  barcode             text,
  is_active           boolean NOT NULL DEFAULT true,
  sort_order          integer NOT NULL DEFAULT 0,
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT price_not_above_mrp CHECK (price_paise <= mrp_paise)
);

CREATE TABLE IF NOT EXISTS price_tiers (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  variant_id   uuid NOT NULL REFERENCES product_variants(id) ON DELETE CASCADE,
  role         user_role NOT NULL CHECK (role IN ('retailer', 'distributor')),
  min_qty      integer NOT NULL CHECK (min_qty >= 1),
  price_paise  integer NOT NULL CHECK (price_paise > 0),
  includes_tax boolean NOT NULL DEFAULT true,
  created_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (variant_id, role, min_qty)
);

CREATE TABLE IF NOT EXISTS media (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  product_id uuid REFERENCES products(id) ON DELETE CASCADE,
  variant_id uuid REFERENCES product_variants(id) ON DELETE CASCADE,
  kind       media_kind NOT NULL DEFAULT 'image',
  url        text NOT NULL,
  alt        text,
  width      integer,
  height     integer,
  sort_order integer NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (product_id IS NOT NULL OR variant_id IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS stock_reservations (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id   uuid NOT NULL,
  variant_id uuid NOT NULL REFERENCES product_variants(id) ON DELETE RESTRICT,
  qty        integer NOT NULL CHECK (qty > 0),
  status     reservation_status NOT NULL DEFAULT 'active',
  expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (order_id, variant_id)
);

CREATE TABLE IF NOT EXISTS stock_movements (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  variant_id    uuid NOT NULL REFERENCES product_variants(id) ON DELETE RESTRICT,
  delta         integer NOT NULL CHECK (delta <> 0),
  balance_after integer NOT NULL CHECK (balance_after >= 0),
  reason        stock_reason NOT NULL,
  order_id      uuid,
  note          text,
  actor_id      uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE OR REPLACE VIEW variant_availability AS
SELECT v.id AS variant_id,
       v.stock_on_hand,
       COALESCE(SUM(r.qty), 0)::integer AS reserved,
       (v.stock_on_hand - COALESCE(SUM(r.qty), 0))::integer AS available
FROM product_variants v
LEFT JOIN stock_reservations r
       ON r.variant_id = v.id AND r.status = 'active' AND r.expires_at > now()
GROUP BY v.id;

CREATE TABLE IF NOT EXISTS pincodes (
  pincode           char(6) PRIMARY KEY CHECK (pincode ~ '^[1-9][0-9]{5}$'),
  city              text NOT NULL,
  district          text,
  state             text NOT NULL,
  state_code        char(2) NOT NULL,
  lat               numeric(9,6) CHECK (lat BETWEEN -90 AND 90),
  lng               numeric(9,6) CHECK (lng BETWEEN -180 AND 180),
  is_serviceable    boolean NOT NULL DEFAULT false,
  delivery_days_min smallint CHECK (delivery_days_min >= 0),
  delivery_days_max smallint CHECK (delivery_days_max >= delivery_days_min),
  shipping_zone     text
);

CREATE TABLE IF NOT EXISTS audit_log (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  actor_id    uuid REFERENCES users(id) ON DELETE SET NULL,
  action      text NOT NULL,
  entity_type text NOT NULL,
  entity_id   text NOT NULL,
  before      jsonb,
  after       jsonb,
  ip          text,
  created_at  timestamptz NOT NULL DEFAULT now()
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_sessions_user            ON sessions (user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expiry          ON sessions (absolute_expires_at) WHERE revoked_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_auth_tokens_lookup       ON auth_tokens (email, purpose, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_users_role               ON users (role) WHERE deleted_at IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_addresses_default  ON addresses (user_id) WHERE is_default;
CREATE INDEX IF NOT EXISTS idx_addresses_user           ON addresses (user_id);
CREATE INDEX IF NOT EXISTS idx_products_active          ON products (sort_order) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS idx_products_name_trgm       ON products USING gin (name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_variants_product         ON product_variants (product_id) WHERE is_active;
CREATE INDEX IF NOT EXISTS idx_media_product            ON media (product_id, sort_order);
CREATE INDEX IF NOT EXISTS idx_reservations_active      ON stock_reservations (variant_id, expires_at) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS idx_stock_movements_variant  ON stock_movements (variant_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_pincodes_city            ON pincodes (lower(city));
CREATE INDEX IF NOT EXISTS idx_audit_entity             ON audit_log (entity_type, entity_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_actor              ON audit_log (actor_id, created_at DESC);

-- Triggers
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'users','addresses','products','product_variants','stock_reservations'
  ] LOOP
    IF NOT EXISTS (
      SELECT 1 FROM pg_trigger WHERE tgname = format('trg_%s_updated', t)
    ) THEN
      EXECUTE format(
        'CREATE TRIGGER trg_%1$s_updated BEFORE UPDATE ON %1$I
         FOR EACH ROW EXECUTE FUNCTION set_updated_at()', t);
    END IF;
  END LOOP;
END $$;
