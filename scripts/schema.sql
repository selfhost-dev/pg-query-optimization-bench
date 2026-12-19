CREATE TABLE customers (
  id bigint PRIMARY KEY,
  email text NOT NULL,
  name text,
  created_at timestamptz NOT NULL
) WITH (autovacuum_enabled = false);

CREATE TABLE products (
  id bigint PRIMARY KEY,
  name text NOT NULL,
  category text,
  price numeric(10,2) NOT NULL
) WITH (autovacuum_enabled = false);

CREATE TABLE orders (
  id bigint PRIMARY KEY,
  customer_id bigint NOT NULL,
  status text NOT NULL,
  created_at timestamptz NOT NULL,
  total numeric(12,2) NOT NULL,
  shipped_at timestamptz
) WITH (autovacuum_enabled = false);

CREATE TABLE order_items (
  id bigint PRIMARY KEY,
  order_id bigint NOT NULL,
  product_id bigint NOT NULL,
  quantity int NOT NULL,
  unit_price numeric(10,2) NOT NULL
) WITH (autovacuum_enabled = false);
