#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
import argparse, csv, os, random
from datetime import datetime, timezone, timedelta

SEED = 42
START = datetime(2024, 1, 1, tzinfo=timezone.utc)
END = datetime(2026, 12, 1, tzinfo=timezone.utc)
SPAN = int((END - START).total_seconds())
STATUSES = ["pending", "paid", "shipped", "delivered", "cancelled", "refunded"]
CUM = [0.10, 0.25, 0.55, 0.80, 0.90, 1.00]
ADJ = ["Blue", "Green", "Red", "Smart", "Mini", "Pro", "Ultra", "Eco", "Classic", "Prime"]
NOUN = ["Widget", "Gadget", "Gizmo", "Sensor", "Router", "Cable", "Lamp", "Chair", "Bottle", "Module"]
CATS = ["electronics", "home", "outdoor", "office", "toys", "tools"]

def ts(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S+00")

def pick_status(r):
    for s, c in zip(STATUSES, CUM):
        if r < c:
            return s
    return STATUSES[-1]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--out", default="data")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    n_cust = max(1, int(1_000_000 * a.scale))
    n_prod = max(1, int(100_000 * a.scale))
    n_ord = max(1, int(10_000_000 * a.scale))
    n_items = max(1, int(30_000_000 * a.scale))

    r = random.Random(SEED)
    with open(f"{a.out}/customers.csv", "w", newline="") as f:
        w = csv.writer(f)
        for i in range(1, n_cust + 1):
            dt = START + timedelta(seconds=r.randrange(SPAN))
            w.writerow([i, f"User{i}@Example.com", f"Customer {i}", ts(dt)])

    r = random.Random(SEED + 1)
    with open(f"{a.out}/products.csv", "w", newline="") as f:
        w = csv.writer(f)
        for i in range(1, n_prod + 1):
            if i % 50 == 0:
                name = f"Widget {ADJ[i % len(ADJ)]} {i}"
            else:
                name = f"{ADJ[r.randrange(len(ADJ))]} {NOUN[r.randrange(len(NOUN))]} {i}"
            w.writerow([i, name, CATS[r.randrange(len(CATS))], f"{r.randint(100, 99999)/100:.2f}"])

    r = random.Random(SEED + 2)
    with open(f"{a.out}/orders.csv", "w", newline="") as f:
        w = csv.writer(f)
        for i in range(1, n_ord + 1):
            cid = r.randint(1, n_cust)
            st = pick_status(r.random())
            created = START + timedelta(seconds=r.randrange(SPAN))
            total = r.randint(100, 1000000) / 100.0
            if st in ("shipped", "delivered"):
                shipped = created + timedelta(days=r.randint(1, 7))
                if shipped > END:
                    shipped = END
                s = ts(shipped)
            else:
                s = ""
            w.writerow([i, cid, st, ts(created), f"{total:.2f}", s])

    r = random.Random(SEED + 3)
    with open(f"{a.out}/order_items.csv", "w", newline="") as f:
        w = csv.writer(f)
        for i in range(1, n_items + 1):
            oid = (i - 1) * n_ord // n_items + 1
            pid = r.randint(1, n_prod)
            w.writerow([i, oid, pid, r.randint(1, 5), f"{r.randint(100, 99999)/100:.2f}"])

    print(f"generated scale={a.scale} customers={n_cust} products={n_prod} orders={n_ord} order_items={n_items} -> {a.out}")

if __name__ == "__main__":
    main()
