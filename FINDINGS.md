# Postgres Query Optimization Benchmark: Findings (2026-12-19)

## Environment

| Item | Measured / confirmed |
|---|---|
| Platform | Selfhost.dev managed PostgreSQL |
| Database | Managed PostgreSQL **18.7** (Ubuntu 18.7-1.pgdg24.04+5, aarch64) |
| Instance | `m7g.large` (2 vCPU / 8 GiB), `ap-south-1`, 100 GB gp3 (3000 IOPS / 125 MB/s), single node |
| Client | EC2 `c7g.large` (2 vCPU / 4 GiB), `ap-south-1`, separate from DB |
| Extensions | `pg_stat_statements 1.12` (enabled at create), `pg_trgm 1.6` (enabled at create), `hypopg` (enabled via Index Advisor switch) |
| Index Advisor | On by default for the new database, hypothetical index checks (HypoPG) on |
| AI review | Not used. **Not measured.** |
| Settings (recorded, not changed) | `shared_buffers=2GB`, `work_mem=16MB`, `effective_cache_size=6GB`, `random_page_cost=1.1`, `effective_io_concurrency=100`, `max_connections=512` |

Details in `results/config.txt`.

## Dataset and size on disk

Fixed seed 42. PKs only; no secondary indexes before the workload: customers **1,000,000**; products **100,000**; orders **10,000,000**; order_items **30,000,000** (3 items/order). `orders.created_at` spans 2024-01-01 to 2026-12-01; statuses pending/paid/shipped/delivered/cancelled/refunded (10/15/30/25/10/10%); `shipped_at` is non-null exactly for shipped and delivered (55% of rows).

- After load + `ANALYZE`, before added indexes: database **3,661 MB**; tables 2,772 MB, indexes 880 MB; orders 945 MB, order_items 2,597 MB, customers 102 MB, products 9,472 kB (`results/db_size_before.txt`).
- After all added indexes: database **5,563 MB**; tables 2,786 MB, indexes 2,769 MB; orders 2,335 MB, order_items 3,066 MB, customers 141 MB, products 13 MB (`results/db_size.txt`).
- Tables were created with `autovacuum_enabled=false` so the stale-stats state could be captured before explicit `ANALYZE`. `ANALYZE` took 1 s. `VACUUM (ANALYZE) orders` was run once for the index-only-scan pattern.

## Finding slow queries with pg_stat_statements

Workload: the query shapes run in a loop, 20 reps (~128 s). The database role is not a superuser, so `pg_stat_statements_reset()` was not available; top-10 below is the **measured delta** between full `pg_stat_statements` dumps before and after the workload, excluding COPY/EXPLAIN/utility and platform queries (`results/pgss_workload_top10.txt`).

Top 10 by total execution time (workload delta):

```text
calls  total_ms   mean_ms   query
   20   31129.5   1556.48   SELECT o.id, o.total, oi.product_id, oi.quantity FROM orders o JOIN order_items oi ON oi.order_id = o.id WHERE o.customer_id = $1
   20   24329.6   1216.48   SELECT * FROM orders ORDER BY created_at DESC, id DESC OFFSET $1 LIMIT $2
   20   24154.9   1207.74   SELECT count(*) FROM orders WHERE EXTRACT($1 FROM created_at) = $2
   40   12539.0    313.47   SELECT * FROM orders WHERE customer_id = $1
   20   10311.7    515.58   SELECT * FROM orders ORDER BY created_at DESC LIMIT $1
   20   10254.3    512.71   SELECT count(*) FROM orders WHERE status = $1 AND shipped_at IS NOT NULL
   20    7425.9    371.29   SELECT * FROM orders WHERE status = $1 AND created_at >= $2 ORDER BY created_at DESC LIMIT $3
   20    4352.3    217.62   SELECT * FROM customers WHERE lower(email) = $1
   20     187.8      9.39   SELECT count(*) FROM products WHERE name LIKE $1
 5940      43.9      0.01   SELECT * FROM orders WHERE id = $1
```

Top 10 by mean is the same order except the last two: `customers lower(email)` (217.62 ms), `products LIKE` (9.39 ms), then `SELECT * FROM orders WHERE id = ANY($1)` (60 calls, 28.1 ms total, 0.47 ms mean) — the N+1 batch rewrite. The single-row `id = $1` lookup is 0.01 ms mean but 5,940 calls (N+1 amplification); client wall time for 100 lookups was 41.4 ms vs 1.17 ms for `= ANY($1)`.

`log_min_duration_statement` and `auto_explain` are customer-settable through the config endpoints; not changed here. PG18 shows BUFFERS in EXPLAIN output without extra options.

## The 10 patterns: measured before -> after

Method: each query warmed up then **20 runs** of `EXPLAIN (ANALYZE, BUFFERS)` from the client EC2; median and p95 execution time parsed from each plan. Before numbers are after `ANALYZE`, PKs only; after numbers are with that pattern's fix applied (earlier fixes remain, noted where they interact). Raw per-run timings: `results/timings.csv`; summaries: `results/summary.csv`, `results/pattern_summary.csv`; all plans: `results/plans/<stage>/`.

| # | Pattern | Before median / p95 (ms) | Fix | After median / p95 (ms) | Index size |
|---|---|---|---|---|---|
| 1 | `orders WHERE customer_id = 123456` | 323.456 / 339.092 | btree(customer_id) | 0.015 / 0.018 | 89 MB plain (final covering 513 MB, see #8) |
| 2 | `ORDER BY created_at DESC LIMIT 20` | 936.170 / 943.956 | btree(created_at DESC) | 0.019 / 0.023 | 213 MB |
| 3 | `status='pending' AND created_at >= ... ORDER BY created_at DESC LIMIT 20` | 379.346 / 380.562 | see below | see below | 22-339 MB variants |
| 4a | `customers WHERE lower(email) = 'user500000@example.com'` | 216.137 / 217.103 | btree(lower(email)) | 0.014 / 0.017 | 39 MB |
| 4b | `count(*) WHERE EXTRACT(YEAR FROM created_at) = 2025` | 1345.010 / 1349.022 | rewrite to `created_at >= '2025-01-01' AND created_at < '2026-01-01'` | 625.108 / 626.868 | 0 MB (used existing created_at index; planner still chose Seq Scan) |
| 5 | `count(*) WHERE name LIKE '%Widget%'` | 10.142 / 10.221 | GIN(name gin_trgm_ops) | 5.180 / 5.425 | 4,184 kB |
| 6 | 100 single-row `id = $1` lookups (N+1) | client wall 41.359 / 41.807; server 1.015 / 1.177 | one `WHERE id = ANY($1)` (no index) | client wall 1.174 / 1.404; server 0.396 / 0.499 | 0 MB |
| 7 | `ORDER BY created_at DESC, id DESC OFFSET 100000 LIMIT 20` | 1431.862 / 1616.559 | keyset `(created_at, id) < ($1,$2)` + btree(created_at DESC, id DESC) | 0.025 / 0.034 keyset; 18.146 / 18.251 same OFFSET | 306 MB |
| 8 | `SELECT *` vs needed columns by `customer_id = $1` | 297.320 / 299.075 vs 300.020 / 305.464 | covering btree(customer_id) INCLUDE (id, status, total) + VACUUM | 0.017 / 0.020 vs 0.013 / 0.015 (Index Only Scan, Heap Fetches 0) | 513 MB |
| 9 | `orders JOIN order_items ON order_items.order_id = orders.id WHERE orders.customer_id = $1` | 2807.036 / 2831.466 | btree(order_items.order_id) | 0.055 / 0.060 | 469 MB |
| 10 | stale stats + correlated `status, shipped_at` | before ANALYZE 747.020 / 772.581; after ANALYZE 698.101 / 720.530 | ANALYZE, then CREATE STATISTICS (dependencies, ndistinct, mcv) | stats isolated: 624.593 / 632.722 (was 625.690 / 636.502 without stats) | 0 MB |

### Pattern 3 details (both composite orders, partial, PG18 skip scan)

Query `SELECT * FROM orders WHERE status='pending' AND created_at >= '2026-09-01' ORDER BY created_at DESC LIMIT 20`:

| Variant | Plan | Median ms | Size |
|---|---|---|---|
| Baseline (PK only) | Seq Scan + Sort | 379.346 | PK only |
| `(status, created_at)` | Index Scan Backward using idx_orders_status_created | 0.018 | 338 MB build (final 339 MB after rebuild) |
| `(created_at, status)` | Index Scan Backward using idx_orders_created_status | 0.021 | 338 MB |
| Partial `(created_at DESC) WHERE status='pending'` | Index Scan using idx_orders_pending_created | 0.023 | **22 MB** |

Note: pattern 2's `(created_at DESC)` index already made this query fast (0.044 ms) before pattern 3's own index, because it scans the newest rows and filters pending.

**PG18 skip scan** (only `(status, created_at)` present vs plain `created_at` index):

- `SELECT * FROM orders WHERE created_at >= ... ORDER BY created_at DESC LIMIT 20`: with `(status, created_at)` the planner chose **Seq Scan + Sort**, index not used, **120.219 ms**; with plain `created_at` index, Index Scan Backward, **0.014 ms**.
- `SELECT count(*) FROM orders WHERE created_at >= ...` (filters only created_at): PG18 used **Parallel Index Only Scan using idx_orders_status_created** with **Index Searches: 7** (skip scan), **37.592 ms**; plain `created_at` index Index Only Scan, Index Searches 1, **36.362 ms** (skip scan +3.4% slower here).
- Equality `SELECT count(*) FROM orders WHERE created_at = '2026-11-20 00:00:00+00'`: **Index Only Scan using idx_orders_status_created**, **Index Searches: 13** (skip scan), **0.046 ms**; plain created_at index **0.013 ms** (3.5x faster).

So PG18 skip scan did use the `(status, created_at)` index for created_at-only count/equality filters, but did not rescue the ORDER BY + LIMIT shape and was slower than a plain `created_at` index.

Plan lines:

```text
-- #1 before
Gather ... -> Parallel Seq Scan on orders  Filter: (customer_id = 123456)  Rows Removed by Filter: 3333330
-- #1 after
Index Scan using idx_orders_customer_id on orders  Index Cond: (customer_id = 123456)

-- #2 before
Limit -> Gather Merge -> Sort (top-N heapsort)  Sort Key: created_at DESC
-- #2 after
Limit -> Index Scan using idx_orders_created_at_desc on orders

-- #5 before
Aggregate -> Seq Scan on products  Filter: (name ~~ '%Widget%')  Rows Removed by Filter: 88324
-- #5 after
Aggregate -> Bitmap Heap Scan on products -> Bitmap Index Scan on idx_products_name_trgm

-- #8 after needed columns
Index Only Scan using idx_orders_customer_cover on orders  Heap Fetches: 0

-- #9 before
Gather -> Parallel Hash Join -> Parallel Seq Scan on order_items (10,000,000 rows/worker loop)
-- #9 after
Nested Loop -> Index Scan using idx_orders_customer_cover + Index Scan using idx_order_items_order_id
```

### Pattern 4 and 10 notes

- Expression index: `lower(email)` lookup went **216.137 -> 0.014 ms**; the planner used `idx_customers_lower_email`. Index Advisor had flagged this statement `insufficient_evidence: expression`.
- `EXTRACT(YEAR FROM created_at) = 2025` went **1345.010 -> 625.108 ms** after rewriting to a half-open date range, but the rewritten query was still a **Parallel Seq Scan** (2025 is ~34% of the table) and the pre-fix range query was already 619.990 ms. The rewrite removed per-row function evaluation (~2.15x); it did not produce an index scan at that selectivity. In the same stage the unchanged EXTRACT query was 1356.640 ms.
- Pattern 10 stale stats: before `ANALYZE`, neither `reltuples` nor column stats existed (`reltuples=-1`); `count(*) WHERE status='shipped' AND shipped_at IS NOT NULL` took **747.020 ms** and planned 14,540 rows/worker (43,620 total) against 999,815 actual rows/worker (~3.0M total). After `ANALYZE`: **698.101 ms**, planned 699,234/worker (2,097,702 total). Actual count 3,033,133.
- `CREATE STATISTICS orders_status_shipped_at (dependencies, ndistinct, mcv) ON status, shipped_at FROM orders` was tested isolated (stats dropped/ANALYZE vs created/ANALYZE, with the pattern-3 status index present). Runtime did not change: `shipped AND shipped_at IS NOT NULL` 625.690 -> 624.593 ms; `pending AND shipped_at IS NULL` 315.126 -> 316.814 ms. The estimate for the correlated null query moved from 597,171 rows (199,057/worker) to 1,297,965 rows (432,655/worker), against actual 1,032,703 — closer, but plan shape and time stayed the same. Planner estimates 597k/1.298M are planner row estimates, not guarantees; runtime is measured.

## Write cost and added index size

Method: **100,000 single-row INSERTs** into `orders` (one statement per row, commit every 1,000 rows), from the client EC2. Not a per-index measurement: the "after" runs have all 7 added indexes in place, but only 4 of them are on `orders`, so only those 4 are updated by these inserts.

```text
run                            rows    elapsed_s   rows/s    ms/row  start_id
pk_only (baseline)         100000      39.066    2559.7     0.391  10000001
after_all_indexes_initial  100000      44.338    2255.4     0.443  10100001
after_all_indexes          100000      55.155    1813.1     0.552  10200001
after_all_indexes_run2     100000      40.456    2471.8     0.405  10300001
```

- Baseline PK-only: **39.066 s** (0.391 ms/row, one run). With the added indexes: **44.338 s**, **55.155 s** and **40.456 s** (three raw runs); median **44.338 s**, **+13.5%** vs baseline, range **+3.6% to +41.2%** (single-client noise; per-index write cost and steady-state write amplification were **not measured**).
- The initial run used the first version of the covering index, `INCLUDE (status, total)` (421 MB). It was then rebuilt as `INCLUDE (id, status, total)` (513 MB) before the other two runs. The number of indexes on `orders` was the same in all three. `insert_bench.log` labels the initial run `after_all_indexes`.
- Added index size: 7 added indexes = **1,975,459,840 bytes = 1,883.9 MiB** (`results/final_indexes.csv`):
  - `idx_order_items_order_id` 469 MB
  - `idx_orders_customer_cover` 513 MB
  - `idx_orders_status_created` 339 MB
  - `idx_orders_created_id` 306 MB
  - `idx_orders_created_at_desc` 213 MB
  - `idx_customers_lower_email` 39 MB
  - `idx_products_name_trgm` 4,184 kB
- Index Advisor's second analysis later flagged `idx_orders_created_at_desc` (214.5 MB / 224,894,976 bytes) as **redundant_index** (covered by `idx_orders_created_id`, medium confidence, `DROP INDEX CONCURRENTLY` suggestion). No `unused_index` finding was available: it requires 7 observed days and this run observed 0.

## Index Advisor: what it found vs what we measured

Pre-fix capture (before any index fix): `status=completed`, `evidence=hypopg`, `ai=not_requested`; 15 statements analyzed, 7 candidates, 7 `missing_index` (all high confidence, `planner_used_index` via HypoPG), 4 `insufficient_evidence` (low). Findings (allowlisted fields): `results/advisor/before_fixes.json`, `results/advisor/after_fixes.json`.

| Advisor recommendation | Advisor confidence / basis | Measured result | Result |
|---|---|---|---|
| `orders(customer_id)` | high, planner_used_index | Pattern 1: 323.456 -> 0.015 ms (Index Scan); pattern 8 needed cols: Index Only Scan with our wider covering index | Confirmed; we added INCLUDE (id,status,total) for index-only scan, advisor proposed plain btree |
| `orders(created_at DESC)` | high, planner_used_index | Pattern 2: 936.170 -> 0.019 ms | Confirmed; later flagged redundant against created_id |
| `orders(status, created_at)` | high, planner_used_index | Pattern 3: 379.346 -> 0.017-0.018 ms | Confirmed (both orders and partial also measured) |
| `orders(created_at DESC, id DESC)` | high, planner_used_index | Pattern 7 keyset: 1141.506 -> 0.025 ms | Confirmed |
| `order_items(order_id)` | high, planner_used_index | Pattern 9: 2807.036 -> 0.055 ms | Confirmed |
| `orders(created_at)` | high, planner_used_index (cost 157065 -> 42417, 73% less), estimated 224 MB | Rewrite still Seq Scan at 34% selectivity (625 ms); plain asc index not created; plain/desc created_at index did give 0.014 ms for ORDER BY LIMIT and 36.4 ms for range count in PG18 skip-scan tests | Partly confirmed: planner cost estimate did not translate into an index plan for the broad 2025 range; no direct measured win for the proposed plain index on that query |
| Partial `orders(status) WHERE shipped_at IS NOT NULL` | high, planner_used_index (cost 147564 -> 111111, 25% less), estimated 127 MB | Not applied or benchmarked; pattern 10 used ANALYZE + CREATE STATISTICS, timing ~625 ms | **Not measured** for this proposed index |
| `insufficient_evidence: expression` lower(email) | low | Expression index: 216.137 -> 0.014 ms | Missed by advisor; measured win |
| `insufficient_evidence: expression` EXTRACT(YEAR) | low | Rewrite: 1345.010 -> 625.108 ms; still Seq Scan | Missed; rewrite win, no index path |
| `insufficient_evidence: pattern` LIKE | low | pg_trgm GIN: 10.142 -> 5.180 ms | Missed; measured win |
| `insufficient_evidence: no_table` multi-count verify query | low | Not one of the 10 patterns; no action | Not applicable |
| N+1 rewrite (pattern 6) | no recommendation (PK already exists) | client wall 41.359 -> 1.174 ms (35x); server 1.015 -> 0.396 ms | Not an index problem; rewrite measured |
| Covering INCLUDE for pattern 8 | only plain `customer_id` proposed; INCLUDE/index-only not proposed | Index Only Scan confirmed only after adding INCLUDE (id,status,total) + VACUUM | Advisor under-specified the covering fix |
| Correlated `CREATE STATISTICS` (pattern 10) | not proposed; proposed a partial status index instead | Stats improved row estimate (597k -> 1.298M vs actual 1.033M), runtime unchanged (~625 ms) | Not flagged by advisor; measured effect on estimate only |

Post-fix second : the 7 original `missing_index` recommendations were `superseded` by the created indexes; 11 `no_index_needed` + 1 `other_cause`; one `redundant_index` as above. No duplicate or unused findings were produced.

## Not measured / caveats

- AI review: not used, so AI review comparisons and AI-suggested indexes are **not measured**.
- Per-index insert cost: only the aggregate before/after was measured; individual index write cost is **not measured**.
- Unused-index findings: requires 7 observed days; observed days = 0.0, so **not measured**.
- The client wall-time N+1 numbers include client process + network round trips; server times come from EXPLAIN ANALYZE execution times summed over 100 single-row statements vs one ANY statement.
- Index build times were not benchmarked; only resulting sizes and query/insert effects were recorded.
- All times are single-client measurements on a cloud host; repeat-run noise is visible in the insert bench and was reported as raw runs rather than hidden.

## Raw artifacts

- `scripts/`: `schema.sql`, `generate_data.py`, `queries.py`, `bench.py`, `workload` subcommand, `patterns.py`, `corrections.py`, `stats_bench.py`, `insert_bench` subcommand, `pgss.py`, `run_sql.py`.
- `results/`: `config.txt`, `summary.csv`, `timings.csv`, `pattern_summary.csv`, `p6_wall.csv`, `insert_bench.csv`, `index_sizes.csv`, `final_indexes.csv`, `db_size_before.txt`, `db_size.txt`, `pgss_top10_workload_total.csv`, `pgss_top10_workload_mean.csv`, `plans/<stage>/` (all 20 EXPLAIN (ANALYZE, BUFFERS) texts per query/stage + median), `advisor/` (Index Advisor findings before and after the fixes, allowlisted fields only).
