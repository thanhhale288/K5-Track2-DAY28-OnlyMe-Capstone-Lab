-- Bảng nguồn (CRM/ERP). Áp dụng bằng make schema. Idempotent.
CREATE TABLE IF NOT EXISTS crm.accounts (
  account_id text PRIMARY KEY,
  name text NOT NULL,
  region text NOT NULL,
  segment text NOT NULL CHECK (segment IN ('SMB','ENT')),
  credit_limit_vnd bigint NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS erp.orders (
  order_id text PRIMARY KEY,
  account_id text NOT NULL REFERENCES crm.accounts(account_id),
  amount_vnd bigint NOT NULL,
  status text NOT NULL CHECK (status IN ('confirmed','pending','cancelled')),
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS erp.credit_requests (
  request_id text PRIMARY KEY,
  account_id text NOT NULL REFERENCES crm.accounts(account_id),
  amount_vnd bigint NOT NULL,
  reason text NOT NULL,
  status text NOT NULL CHECK (status IN ('submitted','rejected')),
  idempotency_key text NOT NULL UNIQUE,
  requested_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
GRANT SELECT ON ALL TABLES IN SCHEMA crm, erp TO cdc_user, ingest_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON crm.accounts, erp.orders TO ingest_user;
GRANT SELECT ON erp.credit_requests TO cdc_user;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_publication WHERE pubname='day28_publication') THEN
    CREATE PUBLICATION day28_publication FOR TABLE crm.accounts, erp.orders, erp.credit_requests;
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS serving.pipeline_state (
  topic text PRIMARY KEY,
  next_offset bigint NOT NULL
);
CREATE TABLE IF NOT EXISTS serving.account_features (
  account_id text PRIMARY KEY,
  name text NOT NULL,
  region text NOT NULL,
  credit_limit_vnd bigint NOT NULL,
  revenue_confirmed_vnd bigint NOT NULL,
  order_count bigint NOT NULL,
  gold_version bigint NOT NULL,
  published_at timestamptz NOT NULL
);
GRANT SELECT, INSERT, UPDATE, DELETE ON serving.pipeline_state, serving.account_features TO app_user, ingest_user;
ALTER TABLE crm.accounts REPLICA IDENTITY FULL;
ALTER TABLE erp.orders REPLICA IDENTITY FULL;
ALTER TABLE erp.credit_requests REPLICA IDENTITY FULL;

ALTER TABLE erp.credit_requests DROP CONSTRAINT IF EXISTS credit_requests_status_check;
ALTER TABLE erp.credit_requests ADD CONSTRAINT credit_requests_status_check CHECK (status IN ('pending_approval','submitted','rejected'));
ALTER TABLE erp.credit_requests ADD COLUMN IF NOT EXISTS approved_by text;
CREATE SEQUENCE IF NOT EXISTS erp.credit_request_seq START 1000;
GRANT USAGE ON SCHEMA crm, erp, serving TO app_user;
GRANT SELECT ON ALL TABLES IN SCHEMA crm, erp TO app_user;
GRANT SELECT, INSERT, UPDATE ON erp.credit_requests TO app_user;
GRANT USAGE, SELECT ON SEQUENCE erp.credit_request_seq TO app_user;
