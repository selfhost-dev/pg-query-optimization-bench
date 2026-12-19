#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["psycopg[binary]>=3.2"]
# ///
import argparse, csv, os
import psycopg
from psycopg import sql
from bench import measure_one, measure_p6

def q(conn, sql, params=None):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall() if cur.description else None

def add_index(conn, stage, pattern, name, ddl, outdir):
    q(conn, ddl)
    size = q(conn, "SELECT pg_relation_size(%s::regclass)", [name])[0][0]
    pretty = q(conn, "SELECT pg_size_pretty(pg_relation_size(%s::regclass))", [name])[0][0]
    with open(os.path.join(outdir, "index_sizes.csv"), "a", newline="") as f:
        csv.writer(f).writerow([stage, pattern, name, size, pretty])
    print(f"INDEX {name}: {pretty} ({size} bytes)")
    return size

def drop_index(conn, name):
    q(conn, sql.SQL("DROP INDEX IF EXISTS {}").format(sql.Identifier(name)))
    print(f"DROPPED {name}")

def run_measure(conn, stage, names, outdir, runs=20, warmup=2):
    for n in names:
        measure_one(conn, n, runs=runs, warmup=warmup, stage=stage, outdir=outdir)

def p1(conn, outdir):
    add_index(conn, "after_p1", "p1", "idx_orders_customer_id",
              "CREATE INDEX idx_orders_customer_id ON orders (customer_id)", outdir)
    run_measure(conn, "after_p1", ["p1_fk"], outdir)

def p2(conn, outdir):
    add_index(conn, "after_p2", "p2", "idx_orders_created_at_desc",
              "CREATE INDEX idx_orders_created_at_desc ON orders (created_at DESC)", outdir)
    run_measure(conn, "after_p2", ["p2_order_by"], outdir)

def p3(conn, outdir):
    run_measure(conn, "p3_before_fix", ["p3_status_created"], outdir)
    if q(conn, "SELECT to_regclass('idx_orders_status_created')")[0][0] is None:
        add_index(conn, "after_p3_composite_status_created", "p3", "idx_orders_status_created",
                  "CREATE INDEX idx_orders_status_created ON orders (status, created_at)", outdir)
    run_measure(conn, "after_p3_composite_status_created", ["p3_status_created"], outdir)
    drop_index(conn, "idx_orders_status_created")
    add_index(conn, "after_p3_composite_created_status", "p3", "idx_orders_created_status",
              "CREATE INDEX idx_orders_created_status ON orders (created_at, status)", outdir)
    run_measure(conn, "after_p3_composite_created_status", ["p3_status_created"], outdir)
    drop_index(conn, "idx_orders_created_status")
    add_index(conn, "after_p3_partial", "p3", "idx_orders_pending_created",
              "CREATE INDEX idx_orders_pending_created ON orders (created_at DESC) WHERE status = 'pending'", outdir)
    run_measure(conn, "after_p3_partial", ["p3_status_created"], outdir)
    drop_index(conn, "idx_orders_pending_created")
    had_p2 = q(conn, "SELECT to_regclass('idx_orders_created_at_desc')")[0][0] is not None
    if had_p2:
        drop_index(conn, "idx_orders_created_at_desc")
    add_index(conn, "p3_skip_scan_status_created", "p3", "idx_orders_status_created",
              "CREATE INDEX idx_orders_status_created ON orders (status, created_at)", outdir)
    run_measure(conn, "p3_skip_scan_status_created", ["p3_skip_scan"], outdir)
    drop_index(conn, "idx_orders_status_created")
    add_index(conn, "p3_skip_scan_plain_created", "p3", "idx_orders_created_at_plain",
              "CREATE INDEX idx_orders_created_at_plain ON orders (created_at)", outdir)
    run_measure(conn, "p3_skip_scan_plain_created", ["p3_skip_scan"], outdir)
    drop_index(conn, "idx_orders_created_at_plain")
    if had_p2:
        add_index(conn, "restore_p2", "p2", "idx_orders_created_at_desc",
                  "CREATE INDEX idx_orders_created_at_desc ON orders (created_at DESC)", outdir)
    add_index(conn, "final_p3", "p3", "idx_orders_status_created",
              "CREATE INDEX idx_orders_status_created ON orders (status, created_at)", outdir)
    run_measure(conn, "after_p3_final", ["p3_status_created"], outdir)

def p4(conn, outdir):
    add_index(conn, "after_p4_expr", "p4", "idx_customers_lower_email",
              "CREATE INDEX idx_customers_lower_email ON customers (lower(email))", outdir)
    run_measure(conn, "after_p4_expr", ["p4_lower_email"], outdir)
    run_measure(conn, "after_p4_rewrite", ["p4_extract_year", "p4_range"], outdir)

def p5(conn, outdir):
    q(conn, "CREATE EXTENSION IF NOT EXISTS pg_trgm")
    add_index(conn, "after_p5_trgm", "p5", "idx_products_name_trgm",
              "CREATE INDEX idx_products_name_trgm ON products USING gin (name gin_trgm_ops)", outdir)
    run_measure(conn, "after_p5_trgm", ["p5_like"], outdir)

def p6(conn, outdir):
    measure_p6(conn, runs=20, warmup=1, stage="after_p6", outdir=outdir)

def p7(conn, outdir):
    add_index(conn, "after_p7", "p7", "idx_orders_created_id",
              "CREATE INDEX idx_orders_created_id ON orders (created_at DESC, id DESC)", outdir)
    run_measure(conn, "after_p7", ["p7_offset", "p7_keyset"], outdir)

def p8(conn, outdir):
    add_index(conn, "after_p8", "p8", "idx_orders_customer_cover",
              "CREATE INDEX idx_orders_customer_cover ON orders (customer_id) INCLUDE (status, total)", outdir)
    run_measure(conn, "after_p8", ["p8_select_star", "p8_needed_cols"], outdir)
    drop_index(conn, "idx_orders_customer_id")

def p9(conn, outdir):
    add_index(conn, "after_p9", "p9", "idx_order_items_order_id",
              "CREATE INDEX idx_order_items_order_id ON order_items (order_id)", outdir)
    run_measure(conn, "after_p9", ["p9_join"], outdir)

def p10(conn, outdir):
    q(conn, "CREATE STATISTICS IF NOT EXISTS orders_status_shipped_at (dependencies, ndistinct) ON status, shipped_at FROM orders")
    q(conn, "ANALYZE orders")
    with open(os.path.join(outdir, "pg_stats_ext_orders.txt"), "w") as f:
        with conn.cursor() as cur:
            cur.execute("SELECT stxname, stxkind FROM pg_statistic_ext WHERE stxname = 'orders_status_shipped_at'")
            f.write(str(cur.fetchall()) + "\n")
    run_measure(conn, "after_p10_stats", ["p10_corr"], outdir)

def sizes(conn, outdir):
    rows = q(conn, """
        SELECT c.relname, i.relname, pg_relation_size(i.oid), pg_size_pretty(pg_relation_size(i.oid)),
               pg_get_indexdef(i.oid)
        FROM pg_index x JOIN pg_class c ON c.oid = x.indrelid
        JOIN pg_class i ON i.oid = x.indexrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
        ORDER BY c.relname, i.relname
    """)
    with open(os.path.join(outdir, "final_indexes.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["table", "index", "bytes", "pretty", "definition"])
        for r in rows:
            w.writerow(r)
            print(r[0], r[1], r[3])
    with open(os.path.join(outdir, "db_size.txt"), "w") as f:
        for label, sql in [
            ("database", "SELECT pg_size_pretty(pg_database_size(current_database()))"),
            ("tables", "SELECT pg_size_pretty(sum(pg_relation_size(relid))) FROM pg_statio_user_tables"),
            ("indexes", "SELECT pg_size_pretty(sum(pg_relation_size(indexrelid))) FROM pg_stat_user_indexes"),
            ("orders", "SELECT pg_size_pretty(pg_total_relation_size('orders'))"),
            ("order_items", "SELECT pg_size_pretty(pg_total_relation_size('order_items'))"),
            ("customers", "SELECT pg_size_pretty(pg_total_relation_size('customers'))"),
            ("products", "SELECT pg_size_pretty(pg_total_relation_size('products'))"),
        ]:
            v = q(conn, sql)[0][0]
            f.write(f"{label}: {v}\n")
            print(label, v)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", default=os.environ.get("DATABASE_URL", ""))
    ap.add_argument("--outdir", default="results")
    ap.add_argument("--pattern", type=int, required=True)
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    fns = {1: p1, 2: p2, 3: p3, 4: p4, 5: p5, 6: p6, 7: p7, 8: p8, 9: p9, 10: p10, 99: sizes}
    with psycopg.connect(a.dsn, autocommit=True) as conn:
        fns[a.pattern](conn, a.outdir)

if __name__ == "__main__":
    main()
