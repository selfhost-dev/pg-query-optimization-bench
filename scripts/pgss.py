#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["psycopg[binary]>=3.2"]
# ///
import argparse, csv, os
import psycopg
from psycopg import sql

BASE = """
SELECT queryid, calls,
       round(total_exec_time::numeric, 2) AS total_ms,
       round(mean_exec_time::numeric, 2) AS mean_ms,
       rows,
       left(regexp_replace(query, '\\s+', ' ', 'g'), 400) AS query
FROM pg_stat_statements
WHERE dbid = (SELECT oid FROM pg_database WHERE datname = current_database())
  AND query NOT ILIKE '%pg_stat_statements%'
  AND query NOT ILIKE '%pg_settings%'
  AND query !~* '^\\s*(COPY|EXPLAIN|BEGIN|COMMIT|ROLLBACK|SET)\\M'
ORDER BY {order} DESC
LIMIT 10
"""

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", default=os.environ.get("DATABASE_URL", ""))
    ap.add_argument("--outdir", default="results")
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()
    if not a.dsn:
        raise SystemExit("set DATABASE_URL or pass --dsn")
    with psycopg.connect(a.dsn, autocommit=True) as conn:
        if a.reset:
            conn.execute("SELECT pg_stat_statements_reset()")
            print("pg_stat_statements reset")
            return
        os.makedirs(a.outdir, exist_ok=True)
        for label, order in [("total", "total_exec_time"), ("mean", "mean_exec_time")]:
            with conn.cursor() as cur:
                cur.execute(sql.SQL(BASE).format(order=sql.Identifier(order)))
                rows = cur.fetchall()
                cols = [d.name for d in cur.description]
            path = os.path.join(a.outdir, f"pgss_top10_workload_{label}.csv")
            with open(path, "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(cols)
                w.writerows(rows)
            print(f"--- top 10 by {label} ({path}) ---")
            for r in rows:
                print(f"{r[1]:6d} calls {float(r[2]):10.1f}ms total {float(r[3]):8.2f}ms mean  {r[5][:110]}")

if __name__ == "__main__":
    main()
