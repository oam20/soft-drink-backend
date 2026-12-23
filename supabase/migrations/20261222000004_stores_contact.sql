-- Phase 5: Store locator and contact enquiries

CREATE TABLE IF NOT EXISTS stores (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name          text NOT NULL,
  store_type    text NOT NULL DEFAULT 'shop',
  address       text NOT NULL,
  city          text NOT NULL,
  state         text NOT NULL,
  pincode       text NOT NULL CHECK (pincode ~ '^[1-9][0-9]{5}$'),
  latitude      numeric(9, 6) NOT NULL CHECK (latitude BETWEEN -90 AND 90),
  longitude     numeric(9, 6) NOT NULL CHECK (longitude BETWEEN -180 AND 180),
  phone         text,
  hours         text,
  directions_url text,
  is_active     boolean NOT NULL DEFAULT true,
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS topic_routes (
  topic           text PRIMARY KEY,
  recipient_email citext NOT NULL,
  is_active       boolean NOT NULL DEFAULT true,
  updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS contact_messages (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name       text NOT NULL,
  email      citext NOT NULL,
  phone      text CHECK (phone IS NULL OR phone ~ '^[6-9][0-9]{9}$'),
  topic      text NOT NULL,
  message    text NOT NULL CHECK (char_length(message) BETWEEN 5 AND 2000),
  status     text NOT NULL DEFAULT 'new',
  source_ip  text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_stores_city_active ON stores (city, is_active);
CREATE INDEX IF NOT EXISTS idx_stores_pincode_active ON stores (pincode, is_active);
CREATE INDEX IF NOT EXISTS idx_contact_status_created ON contact_messages (status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_contact_topic_created ON contact_messages (topic, created_at DESC);

INSERT INTO topic_routes (topic, recipient_email) VALUES
  ('general', 'support@example.com'),
  ('order_support', 'support@example.com'),
  ('partnerships', 'partnerships@example.com'),
  ('press', 'press@example.com'),
  ('careers', 'careers@example.com')
ON CONFLICT (topic) DO NOTHING;
