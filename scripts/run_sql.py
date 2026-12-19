#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["psycopg[binary]>=3.2"]
# ///
import argparse, os, sys
import psycopg

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", default=os.environ.get("DATABASE_URL", ""))
    ap.add_argument("--sql", default="")
    ap.add_argument("--file", default="")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    sql = a.sql
    if a.file:
        sql = open(a.file).read()
    if not sql:
        raise SystemExit("--sql or --file required")
    if not a.dsn:
        raise SystemExit("set DATABASE_URL or pass --dsn")
    with psycopg.connect(a.dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            if cur.description:
                rows = cur.fetchall()
                cols = [d.name for d in cur.description]
                text = "\t".join(cols) + "\n" + "\n".join("\t".join("" if v is None else str(v) for v in r) for r in rows)
            else:
                text = f"OK rowcount={cur.rowcount}"
    print(text)
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        with open(a.out, "w") as f:
            f.write(text + "\n")

if __name__ == "__main__":
    main()
