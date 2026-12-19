#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["psycopg[binary]>=3.2"]
# ///
import argparse, os
import psycopg
from bench import measure_one

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", default=os.environ.get("DATABASE_URL", ""))
    ap.add_argument("--stage", required=True)
    ap.add_argument("--outdir", default="results")
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--analyze", action="store_true")
    a = ap.parse_args()
    if not a.dsn:
        raise SystemExit("set DATABASE_URL or pass --dsn")
    os.makedirs(a.outdir, exist_ok=True)
    with psycopg.connect(a.dsn, autocommit=True) as conn:
        if a.analyze:
            with conn.cursor() as cur:
                cur.execute("ANALYZE")
            print("ANALYZE done")
        measure_one(conn, "p10_corr", runs=a.runs, warmup=2, stage=a.stage, outdir=a.outdir)

if __name__ == "__main__":
    main()
