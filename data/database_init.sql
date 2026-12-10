CREATE TABLE suppliers (
  supplier_id   TEXT PRIMARY KEY,
  name          TEXT NOT NULL,
  country       TEXT,
  reliability_score NUMERIC(3,2)
);
CREATE TABLE warehouses (
  warehouse_id  TEXT PRIMARY KEY,
  city          TEXT NOT NULL,
  capacity      INT
);
CREATE TABLE products (
  product_id    TEXT PRIMARY KEY,
  name          TEXT NOT NULL,
  category      TEXT NOT NULL,
  unit_cost     NUMERIC(10,2),
  supplier_id   TEXT REFERENCES suppliers,
  lead_time_days INT
);
CREATE TABLE inventory (
  product_id    TEXT REFERENCES products,
  warehouse_id  TEXT REFERENCES warehouses,
  quantity      INT NOT NULL,
  safety_stock  INT NOT NULL,
  updated_at    DATE,
  PRIMARY KEY (product_id, warehouse_id)
);
CREATE TABLE orders (
  order_id      BIGINT PRIMARY KEY,
  product_id    TEXT REFERENCES products,
  supplier_id   TEXT REFERENCES suppliers,
  order_date    DATE,
  quantity      INT,
  unit_price    NUMERIC(10,2),
  status        TEXT,
  expected_delivery DATE,
  actual_delivery   DATE
);
CREATE TABLE incidents (
  incident_id   BIGINT PRIMARY KEY,
  product_id    TEXT REFERENCES products,
  warehouse_id  TEXT REFERENCES warehouses,
  incident_date DATE,
  severity      TEXT,
  description   TEXT
);
CREATE INDEX ON orders(product_id);
CREATE INDEX ON inventory(product_id);

