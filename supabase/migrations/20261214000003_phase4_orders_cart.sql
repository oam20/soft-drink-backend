-- Phase 4: Cart, Checkout, Orders, Payments, Refunds, Webhooks, Shipments, Email Log

DO $$ BEGIN
  CREATE TYPE order_status AS ENUM (
    'pending_payment', 'paid', 'processing', 'shipped',
    'out_for_delivery', 'delivered', 'cancelled', 'payment_failed', 'refunded'
  );
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
  CREATE TYPE payment_status AS ENUM (
    'unpaid', 'pending', 'paid', 'failed', 'partially_refunded', 'refunded'
  );
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
  CREATE TYPE payment_row_status AS ENUM ('created', 'authorized', 'captured', 'failed', 'refunded');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
  CREATE TYPE refund_status AS ENUM ('pending', 'processed', 'failed');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
  CREATE TYPE shipment_status AS ENUM (
    'created', 'picked_up', 'in_transit', 'out_for_delivery', 'delivered', 'rto', 'lost'
  );
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
  CREATE TYPE email_status AS ENUM ('queued', 'sent', 'failed');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
  CREATE TYPE webhook_status AS ENUM ('received', 'processed', 'ignored', 'failed');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
  CREATE TYPE actor_type AS ENUM ('system', 'customer', 'admin', 'webhook');
EXCEPTION WHEN duplicate_object THEN null; END $$;

CREATE SEQUENCE IF NOT EXISTS order_no_seq START 1;

CREATE OR REPLACE FUNCTION generate_order_no(prefix text DEFAULT 'SD') RETURNS text AS $$
  SELECT prefix || '-' ||
         to_char(now() AT TIME ZONE 'Asia/Kolkata', 'YYYYMMDD') || '-' ||
         lpad(nextval('order_no_seq')::text, 6, '0');
$$ LANGUAGE sql;

CREATE TABLE IF NOT EXISTS carts (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id            uuid REFERENCES users(id) ON DELETE CASCADE,
  session_token_hash bytea UNIQUE,
  coupon_code        citext,
  created_at         timestamptz NOT NULL DEFAULT now(),
  updated_at         timestamptz NOT NULL DEFAULT now(),
  expires_at         timestamptz NOT NULL DEFAULT (now() + interval '30 days'),
  CHECK (user_id IS NOT NULL OR session_token_hash IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS cart_items (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  cart_id    uuid NOT NULL REFERENCES carts(id) ON DELETE CASCADE,
  variant_id uuid NOT NULL REFERENCES product_variants(id) ON DELETE CASCADE,
  qty        integer NOT NULL CHECK (qty BETWEEN 1 AND 999),
  added_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (cart_id, variant_id)
);

CREATE TABLE IF NOT EXISTS orders (
  id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_no              text NOT NULL UNIQUE DEFAULT generate_order_no(),
  user_id               uuid REFERENCES users(id) ON DELETE SET NULL,
  contact_email         citext NOT NULL,
  contact_phone         text NOT NULL CHECK (contact_phone ~ '^[6-9][0-9]{9}$'),
  status                order_status NOT NULL DEFAULT 'pending_payment',
  payment_status        payment_status NOT NULL DEFAULT 'unpaid',
  currency              char(3) NOT NULL DEFAULT 'INR',
  subtotal_paise        integer NOT NULL CHECK (subtotal_paise >= 0),
  discount_paise        integer NOT NULL DEFAULT 0 CHECK (discount_paise >= 0),
  shipping_paise        integer NOT NULL DEFAULT 0 CHECK (shipping_paise >= 0),
  tax_paise             integer NOT NULL DEFAULT 0 CHECK (tax_paise >= 0),
  total_paise           integer NOT NULL CHECK (total_paise >= 0),
  shipping_address      jsonb NOT NULL,
  billing_address       jsonb,
  place_of_supply_state char(2) NOT NULL,
  razorpay_order_id     text UNIQUE,
  coupon_code           citext,
  idempotency_key       text UNIQUE,
  customer_note         text,
  invoice_no            text UNIQUE,
  invoice_url           text,
  placed_at             timestamptz NOT NULL DEFAULT now(),
  paid_at               timestamptz,
  cancelled_at          timestamptz,
  created_at            timestamptz NOT NULL DEFAULT now(),
  updated_at            timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT total_matches CHECK (total_paise = subtotal_paise - discount_paise + shipping_paise)
);

CREATE TABLE IF NOT EXISTS order_items (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id            uuid NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  variant_id          uuid NOT NULL REFERENCES product_variants(id) ON DELETE RESTRICT,
  sku                 text NOT NULL,
  product_name        text NOT NULL,
  variant_label       text NOT NULL,
  hsn_code            text NOT NULL,
  qty                 integer NOT NULL CHECK (qty > 0),
  unit_price_paise    integer NOT NULL CHECK (unit_price_paise > 0),
  line_gross_paise    integer NOT NULL CHECK (line_gross_paise > 0),
  gst_rate_bps        integer NOT NULL CHECK (gst_rate_bps >= 0),
  taxable_value_paise integer NOT NULL CHECK (taxable_value_paise >= 0),
  cgst_paise          integer NOT NULL DEFAULT 0 CHECK (cgst_paise >= 0),
  sgst_paise          integer NOT NULL DEFAULT 0 CHECK (sgst_paise >= 0),
  igst_paise          integer NOT NULL DEFAULT 0 CHECK (igst_paise >= 0),
  cess_paise          integer NOT NULL DEFAULT 0 CHECK (cess_paise >= 0),
  CONSTRAINT line_math CHECK (line_gross_paise = unit_price_paise * qty),
  CONSTRAINT tax_math  CHECK (line_gross_paise = taxable_value_paise + cgst_paise + sgst_paise + igst_paise + cess_paise),
  CONSTRAINT tax_split CHECK ((igst_paise = 0) OR (cgst_paise = 0 AND sgst_paise = 0))
);

CREATE TABLE IF NOT EXISTS payments (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id            uuid NOT NULL REFERENCES orders(id) ON DELETE RESTRICT,
  provider            text NOT NULL DEFAULT 'razorpay',
  razorpay_order_id   text NOT NULL,
  razorpay_payment_id text UNIQUE,
  status              payment_row_status NOT NULL DEFAULT 'created',
  amount_paise        integer NOT NULL CHECK (amount_paise > 0),
  method              text,
  error_code          text,
  error_description   text,
  raw                 jsonb,
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS refunds (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  payment_id         uuid NOT NULL REFERENCES payments(id) ON DELETE RESTRICT,
  order_id           uuid NOT NULL REFERENCES orders(id) ON DELETE RESTRICT,
  razorpay_refund_id text UNIQUE,
  amount_paise       integer NOT NULL CHECK (amount_paise > 0),
  reason             text,
  status             refund_status NOT NULL DEFAULT 'pending',
  created_by         uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at         timestamptz NOT NULL DEFAULT now(),
  updated_at         timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS webhook_events (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  provider     text NOT NULL DEFAULT 'razorpay',
  event_id     text NOT NULL,
  event_type   text NOT NULL,
  payload      jsonb NOT NULL,
  status       webhook_status NOT NULL DEFAULT 'received',
  error        text,
  received_at  timestamptz NOT NULL DEFAULT now(),
  processed_at timestamptz,
  UNIQUE (provider, event_id)
);

CREATE TABLE IF NOT EXISTS order_events (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  order_id    uuid NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  from_status order_status,
  to_status   order_status,
  event_type  text NOT NULL,
  note        text,
  actor_type  actor_type NOT NULL DEFAULT 'system',
  actor_id    uuid,
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS shipments (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id     uuid NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  carrier      text NOT NULL,
  awb          text,
  tracking_url text,
  status       shipment_status NOT NULL DEFAULT 'created',
  shipped_at   timestamptz,
  delivered_at timestamptz,
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS email_log (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  to_email            citext NOT NULL,
  template            text NOT NULL,
  subject             text,
  status              email_status NOT NULL DEFAULT 'queued',
  provider_message_id text,
  error               text,
  attempts            smallint NOT NULL DEFAULT 0,
  related_order_id    uuid REFERENCES orders(id) ON DELETE SET NULL,
  created_at          timestamptz NOT NULL DEFAULT now(),
  sent_at             timestamptz
);

CREATE INDEX IF NOT EXISTS idx_carts_user          ON carts (user_id);
CREATE INDEX IF NOT EXISTS idx_carts_expiry        ON carts (expires_at);
CREATE INDEX IF NOT EXISTS idx_orders_user         ON orders (user_id, placed_at DESC);
CREATE INDEX IF NOT EXISTS idx_orders_contact      ON orders (contact_email, placed_at DESC);
CREATE INDEX IF NOT EXISTS idx_orders_status       ON orders (status, placed_at DESC);
CREATE INDEX IF NOT EXISTS idx_orders_pending      ON orders (placed_at) WHERE status = 'pending_payment';
CREATE INDEX IF NOT EXISTS idx_order_items_order   ON order_items (order_id);
CREATE INDEX IF NOT EXISTS idx_payments_order      ON payments (order_id);
CREATE INDEX IF NOT EXISTS idx_payments_rzp_order  ON payments (razorpay_order_id);
CREATE INDEX IF NOT EXISTS idx_refunds_order       ON refunds (order_id);
CREATE INDEX IF NOT EXISTS idx_order_events_order  ON order_events (order_id, created_at);
CREATE INDEX IF NOT EXISTS idx_shipments_order     ON shipments (order_id);
CREATE INDEX IF NOT EXISTS idx_shipments_awb       ON shipments (awb) WHERE awb IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_webhook_events_stat ON webhook_events (status, received_at);
CREATE INDEX IF NOT EXISTS idx_email_log_status    ON email_log (status, created_at) WHERE status <> 'sent';

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'carts','orders','payments','refunds','shipments'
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
