#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["psycopg[binary]>=3.2"]
# ///
import argparse, csv, os
import psycopg
from bench import measure_one
from patterns import q, add_index, drop_index, sizes

def run(conn, stage, names, outdir):
    for n in names:
        measure_one(conn, n, runs=20, warmup=2, stage=stage, outdir=outdir)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", default=os.environ.get("DATABASE_URL", ""))
    ap.add_argument("--outdir", default=os.environ.get("OUTDIR", "results"))
    a = ap.parse_args()
    if not a.dsn:
        raise SystemExit("set DATABASE_URL or pass --dsn")
    outdir = a.outdir
    os.makedirs(outdir, exist_ok=True)
    with psycopg.connect(a.dsn, autocommit=True) as conn:
        print("=== P5 corrected term measurement ===")
        drop_index(conn, "idx_products_name_trgm")
        run(conn, "before_p5_match", ["p5_like"], outdir)
        add_index(conn, "after_p5_match", "p5", "idx_products_name_trgm",
                  "CREATE INDEX idx_products_name_trgm ON products USING gin (name gin_trgm_ops)", outdir)
        run(conn, "after_p5_match", ["p5_like"], outdir)

        print("=== P8 covering INCLUDE (id, status, total) + VACUUM ===")
        drop_index(conn, "idx_orders_customer_cover")
        add_index(conn, "after_p8_indexonly", "p8", "idx_orders_customer_cover",
                  "CREATE INDEX idx_orders_customer_cover ON orders (customer_id) INCLUDE (id, status, total)", outdir)
        q(conn, "VACUUM (ANALYZE) orders")
        run(conn, "after_p8_indexonly", ["p8_select_star", "p8_needed_cols"], outdir)

        print("=== P3 skip scan corrected (count/equality filtering only created_at) ===")
        drop_index(conn, "idx_orders_created_at_desc")
        drop_index(conn, "idx_orders_created_id")
        run(conn, "p3_skip2_status_created", ["p3_skip_count", "p3_skip_eq"], outdir)
        drop_index(conn, "idx_orders_status_created")
        add_index(conn, "p3_skip2_plain_created", "p3", "idx_orders_created_at_plain",
                  "CREATE INDEX idx_orders_created_at_plain ON orders (created_at)", outdir)
        run(conn, "p3_skip2_plain_created", ["p3_skip_count", "p3_skip_eq"], outdir)
        drop_index(conn, "idx_orders_created_at_plain")
        add_index(conn, "restore_p3_final", "p3", "idx_orders_status_created",
                  "CREATE INDEX idx_orders_status_created ON orders (status, created_at)", outdir)
        add_index(conn, "restore_p2_final", "p2", "idx_orders_created_at_desc",
                  "CREATE INDEX idx_orders_created_at_desc ON orders (created_at DESC)", outdir)
        add_index(conn, "restore_p7_final", "p7", "idx_orders_created_id",
                  "CREATE INDEX idx_orders_created_id ON orders (created_at DESC, id DESC)", outdir)

        print("=== P10 CREATE STATISTICS isolated (with mcv) ===")
        q(conn, "DROP STATISTICS IF EXISTS orders_status_shipped_at")
        q(conn, "ANALYZE orders")
        run(conn, "p10_no_stats_final_indexes", ["p10_corr", "p10_corr_null"], outdir)
        q(conn, "CREATE STATISTICS orders_status_shipped_at (dependencies, ndistinct, mcv) ON status, shipped_at FROM orders")
        q(conn, "ANALYZE orders")
        run(conn, "after_p10_stats_mcv", ["p10_corr", "p10_corr_null"], outdir)
        with open(os.path.join(outdir, "pg_stats_ext_orders.txt"), "w") as f:
            with conn.cursor() as cur:
                cur.execute("SELECT statistics_name, attnames, kinds, n_distinct, dependencies, most_common_vals, most_common_freqs FROM pg_stats_ext WHERE statistics_name='orders_status_shipped_at'")
                f.write(str(cur.fetchall()) + "\n")

        print("=== final sizes ===")
        sizes(conn, outdir)

if __name__ == "__main__":
    main()
