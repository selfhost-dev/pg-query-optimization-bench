# Postgres query optimization, measured

Scripts and raw results for a benchmark of 10 common slow-query patterns on PostgreSQL 18: each one timed before and after its fix, on one 10-million-order dataset.

- Findings and method: [FINDINGS.md](FINDINGS.md)
- Per-run timings, plans and sizes: [results/](results/)
- Scripts: [scripts/](scripts/)

## Setup used

PostgreSQL 18.7, Selfhost.dev managed instance m7g.large (2 vCPU / 8 GiB), ap-south-1, 100 GB gp3. Client: a separate c7g.large in the same region. Run on 2026-12-19. Details: [results/config.txt](results/config.txt).

## Run it yourself

Requirements: [uv](https://docs.astral.sh/uv/), PostgreSQL 18 (skip scan needs 18), `pg_stat_statements` in `shared_preload_libraries`, and the `pg_trgm` extension.

All scripts read the connection string from `DATABASE_URL`, or `--dsn`. Nothing is hardcoded. Use a database you can throw away: the scripts create and drop tables and indexes.

```sh
export DATABASE_URL='postgresql://user@host:5432/bench?sslmode=require'

psql "$DATABASE_URL" -f scripts/schema.sql
uv run scripts/generate_data.py --scale 1 --out data
for t in customers products orders order_items; do
  psql "$DATABASE_URL" -c "\\copy $t FROM 'data/$t.csv' WITH (FORMAT csv)"
done

uv run scripts/stats_bench.py --stage before_analyze_stale
uv run scripts/stats_bench.py --stage after_analyze --analyze

uv run scripts/pgss.py --reset
uv run scripts/bench.py workload --reps 20
uv run scripts/pgss.py --outdir results

uv run scripts/bench.py measure --stage before --outdir results
uv run scripts/bench.py insert-bench --label pk_only --outdir results

for p in 1 2 3 4 5 6 7 8 9 10; do
  uv run scripts/patterns.py --pattern $p --outdir results
done
uv run scripts/corrections.py --outdir results
uv run scripts/patterns.py --pattern 99 --outdir results

uv run scripts/bench.py insert-bench --label after_all_indexes --outdir results
```

What each step does:

| Step | Output |
|---|---|
| `stats_bench.py` | Pattern 10: the correlated query on stale stats, then after `ANALYZE` |
| `pgss.py --reset`, `workload`, `pgss.py` | The top 10 queries by total and mean time, from a clean `pg_stat_statements` (`pgss_top10_workload_*.csv`) |
| `bench.py measure --stage before` | Baseline timings and plans for every query, with only primary keys |
| `insert-bench` | 100,000 inserts with only primary keys, and again with every index added |
| `patterns.py --pattern N` | Adds pattern N's fix and measures it again (`plans/after_pN*`, `index_sizes.csv`) |
| `corrections.py` | Follow-up checks: pattern 5 with a matching search term, the pattern 8 index-only scan after `VACUUM`, the PG18 skip-scan variants of pattern 3, and pattern 10 statistics with `mcv` |
| `patterns.py --pattern 99` | Final index list and database size |

Each step appends to the CSVs in `--outdir`, so start from an empty folder to get a clean set.

`scripts/run_sql.py` runs whatever SQL you pass it (`--sql` or `--file`) against `DATABASE_URL`, with autocommit. It is a helper for the steps above, not part of the measurement.

## License

MIT. See [LICENSE](LICENSE).
