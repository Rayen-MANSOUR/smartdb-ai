-- Migration 002 : modèle NovaTel Networks (additive et idempotente).
-- Aucune table ni colonne V1 n'est renommée ou supprimée.

CREATE TABLE IF NOT EXISTS product_families (
  family_code TEXT PRIMARY KEY,
  label       TEXT NOT NULL,
  category    TEXT NOT NULL,
  description TEXT
);

CREATE TABLE IF NOT EXISTS contracts (
  contract_id TEXT PRIMARY KEY,
  supplier_id TEXT NOT NULL REFERENCES suppliers,
  start_date  DATE NOT NULL,
  end_date    DATE NOT NULL,
  sla_delivery_days INT NOT NULL CHECK (sla_delivery_days > 0),
  late_penalty_pct_per_week NUMERIC(4,2) NOT NULL CHECK (late_penalty_pct_per_week >= 0),
  penalty_cap_pct NUMERIC(4,1) NOT NULL CHECK (penalty_cap_pct >= 0),
  min_order_value NUMERIC(12,2),
  incoterm    TEXT,
  status      TEXT NOT NULL CHECK (status IN ('active', 'expired', 'terminated')),
  doc_id      TEXT,
  CHECK (end_date > start_date)
);

CREATE TABLE IF NOT EXISTS contract_items (
  contract_id TEXT REFERENCES contracts,
  product_id  TEXT REFERENCES products,
  negotiated_price NUMERIC(10,2) NOT NULL CHECK (negotiated_price > 0),
  min_qty     INT,
  valid_from  DATE,
  valid_to    DATE,
  PRIMARY KEY (contract_id, product_id)
);

CREATE TABLE IF NOT EXISTS product_substitutions (
  sub_id      TEXT PRIMARY KEY,
  product_id  TEXT NOT NULL REFERENCES products,
  substitute_product_id TEXT NOT NULL REFERENCES products,
  compatibility TEXT NOT NULL CHECK (compatibility IN ('full', 'partial')),
  conditions  TEXT,
  validated   BOOLEAN NOT NULL DEFAULT FALSE,
  valid_from  DATE,
  doc_id      TEXT,
  CHECK (product_id <> substitute_product_id)
);

CREATE TABLE IF NOT EXISTS sites (
  site_id     TEXT PRIMARY KEY,
  city        TEXT NOT NULL,
  region      TEXT NOT NULL,
  kind        TEXT NOT NULL CHECK (kind IN ('pylone', 'shelter', 'nro')),
  commissioning_date DATE
);

CREATE TABLE IF NOT EXISTS failure_codes (
  failure_code TEXT PRIMARY KEY,
  label        TEXT NOT NULL,
  family_code  TEXT REFERENCES product_families
);

CREATE TABLE IF NOT EXISTS assets (
  asset_id    TEXT PRIMARY KEY,
  product_id  TEXT NOT NULL REFERENCES products,
  site_id     TEXT NOT NULL REFERENCES sites,
  serial_number TEXT,
  install_date DATE,
  firmware_version TEXT,
  status      TEXT NOT NULL CHECK (status IN ('in_service', 'spare', 'retired'))
);

CREATE TABLE IF NOT EXISTS work_orders (
  wo_id       TEXT PRIMARY KEY,
  asset_id    TEXT NOT NULL REFERENCES assets,
  site_id     TEXT NOT NULL REFERENCES sites,
  kind        TEXT NOT NULL CHECK (kind IN ('preventive', 'corrective')),
  opened_date DATE NOT NULL,
  closed_date DATE,
  failure_code TEXT REFERENCES failure_codes,
  status      TEXT NOT NULL CHECK (status IN ('planned', 'open', 'closed')),
  technician_team TEXT,
  CHECK (closed_date IS NULL OR closed_date >= opened_date)
);

CREATE TABLE IF NOT EXISTS work_order_parts (
  wo_id       TEXT REFERENCES work_orders,
  product_id  TEXT REFERENCES products,
  quantity    INT NOT NULL CHECK (quantity > 0),
  warehouse_id TEXT REFERENCES warehouses,
  PRIMARY KEY (wo_id, product_id)
);

-- Colonnes ajoutées aux tables V1 (nullable ou avec défaut : le code V1 n'est pas affecté).
ALTER TABLE suppliers  ADD COLUMN IF NOT EXISTS tier TEXT CHECK (tier IN ('strategic', 'preferred', 'standard'));
ALTER TABLE suppliers  ADD COLUMN IF NOT EXISTS payment_terms_days INT;
ALTER TABLE suppliers  ADD COLUMN IF NOT EXISTS risk_rating TEXT CHECK (risk_rating IN ('low', 'medium', 'high'));
ALTER TABLE suppliers  ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT TRUE;

ALTER TABLE warehouses ADD COLUMN IF NOT EXISTS region TEXT;
ALTER TABLE warehouses ADD COLUMN IF NOT EXISTS kind TEXT CHECK (kind IN ('central', 'regional'));

ALTER TABLE products   ADD COLUMN IF NOT EXISTS family_code TEXT REFERENCES product_families;
ALTER TABLE products   ADD COLUMN IF NOT EXISTS mpn TEXT;
ALTER TABLE products   ADD COLUMN IF NOT EXISTS lifecycle_status TEXT CHECK (lifecycle_status IN ('active', 'eol_announced', 'eol'));
ALTER TABLE products   ADD COLUMN IF NOT EXISTS criticality TEXT CHECK (criticality IN ('A', 'B', 'C'));
ALTER TABLE products   ADD COLUMN IF NOT EXISTS uom TEXT;

ALTER TABLE inventory  ADD COLUMN IF NOT EXISTS reserved_quantity INT NOT NULL DEFAULT 0;
ALTER TABLE inventory  ADD COLUMN IF NOT EXISTS reorder_point INT;

ALTER TABLE orders     ADD COLUMN IF NOT EXISTS po_number TEXT UNIQUE;
ALTER TABLE orders     ADD COLUMN IF NOT EXISTS contract_id TEXT REFERENCES contracts;
ALTER TABLE orders     ADD COLUMN IF NOT EXISTS warehouse_id TEXT REFERENCES warehouses;
ALTER TABLE orders     ADD COLUMN IF NOT EXISTS currency TEXT NOT NULL DEFAULT 'EUR';

ALTER TABLE incidents  ADD COLUMN IF NOT EXISTS incident_type TEXT;
ALTER TABLE incidents  ADD COLUMN IF NOT EXISTS status TEXT CHECK (status IN ('open', 'closed'));
ALTER TABLE incidents  ADD COLUMN IF NOT EXISTS closed_date DATE;
ALTER TABLE incidents  ADD COLUMN IF NOT EXISTS wo_id TEXT REFERENCES work_orders;
ALTER TABLE incidents  ADD COLUMN IF NOT EXISTS asset_id TEXT REFERENCES assets;

-- Contraintes sur colonnes V1 (les données V1 les respectent déjà).
ALTER TABLE orders DROP CONSTRAINT IF EXISTS orders_status_check;
ALTER TABLE orders ADD CONSTRAINT orders_status_check
  CHECK (status IN ('delivered', 'delayed', 'pending', 'shipped', 'cancelled'));
ALTER TABLE incidents DROP CONSTRAINT IF EXISTS incidents_severity_check;
ALTER TABLE incidents ADD CONSTRAINT incidents_severity_check
  CHECK (severity IN ('low', 'medium', 'high', 'critical'));
ALTER TABLE inventory DROP CONSTRAINT IF EXISTS inventory_quantity_check;
ALTER TABLE inventory ADD CONSTRAINT inventory_quantity_check CHECK (quantity >= 0);

CREATE INDEX IF NOT EXISTS idx_orders_date ON orders(order_date);
CREATE INDEX IF NOT EXISTS idx_orders_contract ON orders(contract_id);
CREATE INDEX IF NOT EXISTS idx_incidents_date ON incidents(incident_date);
CREATE INDEX IF NOT EXISTS idx_assets_site ON assets(site_id);
CREATE INDEX IF NOT EXISTS idx_work_orders_asset ON work_orders(asset_id);

-- Le rôle lecture seule doit voir les nouvelles tables.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'agent_ro') THEN
    GRANT SELECT ON ALL TABLES IN SCHEMA public TO agent_ro;
  END IF;
END $$;
