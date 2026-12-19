#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["psycopg[binary]>=3.2"]
# ///
import argparse, csv, os, statistics, time, math, random
import psycopg
from queries import QUERIES, resolve_params, P6_IDS, CUSTOMER_ID

DEFAULT_DSN = os.environ.get("DATABASE_URL", "")

def p95(xs):
    if not xs:
        return None
    s = sorted(xs)
    i = min(len(s) - 1, math.ceil(0.95 * len(s)) - 1)
    return s[i]

def parse_ms(text):
    ex = pl = None
    for line in text.splitlines():
        if line.startswith("Execution Time:"):
            ex = float(line.split(":", 1)[1].strip().split()[0])
        elif line.startswith("Planning Time:"):
            pl = float(line.split(":", 1)[1].strip().split()[0])
    return ex, pl

def explain_run(conn, sql, params):
    with conn.cursor() as cur:
        cur.execute("EXPLAIN (ANALYZE, BUFFERS) " + sql, params)
        plan = "\n".join(r[0] for r in cur.fetchall())
    ex, pl = parse_ms(plan)
    return ex, pl, plan

def measure_one(conn, name, runs=20, warmup=2, stage="stage", outdir="results", save_plans=True):
    if name not in QUERIES:
        raise SystemExit(f"unknown query {name}")
    sql, params = QUERIES[name]
    params = resolve_params(conn, name, params)
    pdir = os.path.join(outdir, "plans", stage)
    if save_plans:
        os.makedirs(pdir, exist_ok=True)
    for _ in range(warmup):
        with conn.cursor() as cur:
            cur.execute(sql, params)
            cur.fetchall()
    execs, plans_ms, plan_texts = [], [], []
    for i in range(runs):
        ex, pl, plan = explain_run(conn, sql, params)
        execs.append(ex); plans_ms.append(pl)
        plan_texts.append(plan)
        if save_plans:
            with open(os.path.join(pdir, f"{name}_run{i+1}.txt"), "w") as f:
                f.write(plan + "\n")
    med = statistics.median(execs)
    p = p95(execs)
    med_i = sorted(range(len(execs)), key=lambda i: execs[i])[len(execs)//2]
    if save_plans:
        with open(os.path.join(pdir, f"{name}_median.txt"), "w") as f:
            f.write(plan_texts[med_i] + "\n")
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "timings.csv"), "a", newline="") as f:
        w = csv.writer(f)
        for i, (ex, pl) in enumerate(zip(execs, plans_ms)):
            w.writerow([stage, name, i+1, f"{ex:.3f}", f"{pl:.3f}"])
    with open(os.path.join(outdir, "summary.csv"), "a", newline="") as f:
        w = csv.writer(f)
        w.writerow([stage, name, f"{med:.3f}", f"{p:.3f}", f"{min(execs):.3f}", f"{max(execs):.3f}", runs, f"{statistics.median(plans_ms):.3f}"])
    print(f"{stage:20s} {name:22s} median={med:.3f}ms p95={p:.3f}ms")
    return {"stage": stage, "query": name, "median_ms": med, "p95_ms": p, "runs": execs}

def measure_p6(conn, runs=20, warmup=1, stage="before", outdir="results"):
    os.makedirs(outdir, exist_ok=True)
    pdir = os.path.join(outdir, "plans", stage)
    os.makedirs(pdir, exist_ok=True)
    single_sql = "SELECT * FROM orders WHERE id = %s"
    any_sql = "SELECT * FROM orders WHERE id = ANY(%s)"
    for _ in range(warmup):
        with conn.cursor() as cur:
            for oid in P6_IDS:
                cur.execute(single_sql, [oid]); cur.fetchall()
            cur.execute(any_sql, [P6_IDS]); cur.fetchall()
    server_np1, server_any, wall_np1, wall_any = [], [], [], []
    any_plans = []
    one_plan = None
    for i in range(runs):
        total = 0.0
        for oid in P6_IDS:
            ex, pl, plan = explain_run(conn, single_sql, [oid])
            total += ex
            if one_plan is None:
                one_plan = plan
        server_np1.append(total)
        ex, pl, plan = explain_run(conn, any_sql, [P6_IDS])
        server_any.append(ex); any_plans.append(plan)
    for i in range(runs):
        t0 = time.perf_counter()
        with conn.cursor() as cur:
            for oid in P6_IDS:
                cur.execute(single_sql, [oid]); cur.fetchall()
        wall_np1.append((time.perf_counter() - t0) * 1000)
        t0 = time.perf_counter()
        with conn.cursor() as cur:
            cur.execute(any_sql, [P6_IDS]); cur.fetchall()
        wall_any.append((time.perf_counter() - t0) * 1000)
    with open(os.path.join(pdir, "p6_nplus1_single.txt"), "w") as f:
        f.write(one_plan + "\n")
    med_i = sorted(range(len(server_any)), key=lambda i: server_any[i])[len(server_any)//2]
    with open(os.path.join(pdir, "p6_any_median.txt"), "w") as f:
        f.write(any_plans[med_i] + "\n")
    rows = [
        (f"{stage}_server_ms", "p6_nplus1_100x", server_np1),
        (f"{stage}_server_ms", "p6_any", server_any),
        (f"{stage}_client_wall_ms", "p6_nplus1_100x", wall_np1),
        (f"{stage}_client_wall_ms", "p6_any", wall_any),
    ]
    with open(os.path.join(outdir, "p6_wall.csv"), "a", newline="") as f:
        w = csv.writer(f)
        w.writerow(["stage", "metric", "query", "median_ms", "p95_ms", "min_ms", "max_ms", "runs"])
        for st, q, vals in rows:
            w.writerow([st, "server" if "server" in st else "client_wall", q, f"{statistics.median(vals):.3f}", f"{p95(vals):.3f}", f"{min(vals):.3f}", f"{max(vals):.3f}", runs])
            print(f"{st:32s} {q:16s} median={statistics.median(vals):.3f}ms p95={p95(vals):.3f}ms")
    return rows

def do_measure(a):
    os.makedirs(a.outdir, exist_ok=True)
    with psycopg.connect(a.dsn, autocommit=True) as conn:
        names = [n.strip() for n in a.queries.split(",")] if a.queries else list(QUERIES.keys())
        if "p6" in names:
            names = [n for n in names if n != "p6"]
            measure_p6(conn, runs=a.runs, warmup=a.warmup, stage=a.stage, outdir=a.outdir)
        for n in names:
            measure_one(conn, n, runs=a.runs, warmup=a.warmup, stage=a.stage, outdir=a.outdir)

def do_workload(a):
    reps = a.reps
    shapes = [
        ("p1_fk", QUERIES["p1_fk"]),
        ("p2_order_by", QUERIES["p2_order_by"]),
        ("p3_status_created", QUERIES["p3_status_created"]),
        ("p4_lower_email", QUERIES["p4_lower_email"]),
        ("p4_extract_year", QUERIES["p4_extract_year"]),
        ("p5_like", QUERIES["p5_like"]),
        ("p7_offset", QUERIES["p7_offset"]),
        ("p8_select_star", QUERIES["p8_select_star"]),
        ("p9_join", QUERIES["p9_join"]),
        ("p10_corr", QUERIES["p10_corr"]),
    ]
    t0 = time.perf_counter()
    with psycopg.connect(a.dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            for r in range(reps):
                for name, (sql, params) in shapes:
                    params = resolve_params(conn, name, params)
                    cur.execute(sql, params); cur.fetchall()
                for _ in range(2):
                    for oid in P6_IDS:
                        cur.execute("SELECT * FROM orders WHERE id = %s", [oid]); cur.fetchone()
                    cur.execute("SELECT * FROM orders WHERE id = ANY(%s)", [P6_IDS]); cur.fetchall()
                for oid in P6_IDS:
                    cur.execute("SELECT * FROM orders WHERE id = %s", [oid]); cur.fetchone()
                cur.execute("SELECT * FROM orders WHERE id = ANY(%s)", [P6_IDS]); cur.fetchall()
                if (r + 1) % 5 == 0 or r + 1 == reps:
                    print(f"workload rep {r+1}/{reps} elapsed={time.perf_counter()-t0:.1f}s", flush=True)
    print(f"workload done reps={reps} elapsed={time.perf_counter()-t0:.1f}s")

def do_insert(a):
    os.makedirs(a.outdir, exist_ok=True)
    rnd = random.Random(a.seed)
    with psycopg.connect(a.dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(MAX(id), 0) FROM orders")
            start_id = cur.fetchone()[0] + 1
        conn.commit()
        t0 = time.perf_counter()
        inserted = 0
        with conn.cursor() as cur:
            for i in range(a.rows):
                oid = start_id + i
                cid = rnd.randint(1, a.customers)
                st = rnd.choice(["pending", "paid", "shipped", "delivered", "cancelled", "refunded"])
                created = "2026-12-01 00:00:00+00"
                total = round(rnd.randint(100, 1000000) / 100.0, 2)
                shipped = "2026-12-02 00:00:00+00" if st in ("shipped", "delivered") else None
                cur.execute(
                    "INSERT INTO orders (id, customer_id, status, created_at, total, shipped_at) VALUES (%s,%s,%s,%s,%s,%s)",
                    (oid, cid, st, created, total, shipped),
                )
                inserted += 1
                if inserted % a.commit_every == 0:
                    conn.commit()
        conn.commit()
        elapsed = time.perf_counter() - t0
    with open(os.path.join(a.outdir, "insert_bench.csv"), "a", newline="") as f:
        w = csv.writer(f)
        w.writerow([a.label, a.rows, f"{elapsed:.3f}", f"{a.rows/elapsed:.1f}", f"{elapsed/a.rows*1000:.3f}", a.commit_every, start_id])
    print(f"insert_bench label={a.label} rows={a.rows} elapsed={elapsed:.3f}s rows/s={a.rows/elapsed:.1f} commit_every={a.commit_every}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", default=os.environ.get("DATABASE_URL", ""))
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("measure")
    m.add_argument("--stage", default="stage")
    m.add_argument("--queries", default="")
    m.add_argument("--runs", type=int, default=20)
    m.add_argument("--warmup", type=int, default=2)
    m.add_argument("--outdir", default="results")
    m.set_defaults(fn=do_measure)
    w = sub.add_parser("workload")
    w.add_argument("--reps", type=int, default=20)
    w.set_defaults(fn=do_workload)
    ib = sub.add_parser("insert-bench")
    ib.add_argument("--rows", type=int, default=100000)
    ib.add_argument("--label", required=True)
    ib.add_argument("--outdir", default="results")
    ib.add_argument("--commit-every", type=int, default=1000)
    ib.add_argument("--seed", type=int, default=99)
    ib.add_argument("--customers", type=int, default=1000000)
    ib.set_defaults(fn=do_insert)
    a = ap.parse_args()
    if not a.dsn:
        raise SystemExit("DATABASE_URL or --dsn required")
    a.fn(a)

if __name__ == "__main__":
    main()
