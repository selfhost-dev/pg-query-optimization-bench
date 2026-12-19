import os

SCALE = float(os.environ.get("BENCH_SCALE", "1"))
FULL = SCALE >= 1
N_CUST = max(1, int(1_000_000 * SCALE))
N_PROD = max(1, int(100_000 * SCALE))
N_ORD = max(1, int(10_000_000 * SCALE))

CUSTOMER_ID = 123456 if FULL else max(1, int(1234 * 1))
_email_id = 500000 if FULL else min(N_CUST, 5000)
EMAIL = f"user{_email_id}@example.com"
LIKE_TERM = "%Widget%"
P7_OFFSET = 100000 if FULL else 1000
if FULL:
    P6_IDS = [1000 + i * 100000 for i in range(100)]
else:
    step = max(1, (N_ORD - 2000) // 100)
    P6_IDS = [1 + i * step for i in range(100)]
P3_STATUS = "pending"
P3_SINCE = "2026-09-01 00:00:00+00"
P3_SKIP_SINCE = "2026-11-20 00:00:00+00"
P10_STATUS = "shipped"

QUERIES = {
    "p1_fk": ("SELECT * FROM orders WHERE customer_id = %s", [CUSTOMER_ID]),
    "p2_order_by": ("SELECT * FROM orders ORDER BY created_at DESC LIMIT 20", []),
    "p3_status_created": ("SELECT * FROM orders WHERE status = %s AND created_at >= %s ORDER BY created_at DESC LIMIT 20", [P3_STATUS, P3_SINCE]),
    "p3_skip_scan": ("SELECT * FROM orders WHERE created_at >= %s ORDER BY created_at DESC LIMIT 20", [P3_SKIP_SINCE]),
    "p3_skip_count": ("SELECT count(*) FROM orders WHERE created_at >= %s", [P3_SKIP_SINCE]),
    "p3_skip_eq": ("SELECT count(*) FROM orders WHERE created_at = %s", [P3_SKIP_SINCE]),
    "p4_lower_email": ("SELECT * FROM customers WHERE lower(email) = %s", [EMAIL]),
    "p4_extract_year": ("SELECT count(*) FROM orders WHERE EXTRACT(YEAR FROM created_at) = 2025", []),
    "p4_range": ("SELECT count(*) FROM orders WHERE created_at >= %s AND created_at < %s", ["2025-01-01 00:00:00+00", "2026-01-01 00:00:00+00"]),
    "p5_like": ("SELECT count(*) FROM products WHERE name LIKE %s", [LIKE_TERM]),
    "p7_offset": ("SELECT * FROM orders ORDER BY created_at DESC, id DESC OFFSET %s LIMIT 20", [P7_OFFSET]),
    "p7_keyset": ("SELECT * FROM orders WHERE (created_at, id) < (%s, %s) ORDER BY created_at DESC, id DESC LIMIT 20", "p7_dynamic"),
    "p8_select_star": ("SELECT * FROM orders WHERE customer_id = %s", [CUSTOMER_ID]),
    "p8_needed_cols": ("SELECT id, status, total FROM orders WHERE customer_id = %s", [CUSTOMER_ID]),
    "p9_join": ("SELECT o.id, o.total, oi.product_id, oi.quantity FROM orders o JOIN order_items oi ON oi.order_id = o.id WHERE o.customer_id = %s", [CUSTOMER_ID]),
    "p10_corr": ("SELECT count(*) FROM orders WHERE status = %s AND shipped_at IS NOT NULL", [P10_STATUS]),
    "p10_corr_null": ("SELECT count(*) FROM orders WHERE status = %s AND shipped_at IS NULL", ["pending"]),
}

def resolve_params(conn, name, params):
    if params == "p7_dynamic":
        with conn.cursor() as cur:
            cur.execute("SELECT created_at, id FROM orders ORDER BY created_at DESC, id DESC OFFSET %s LIMIT 1", [P7_OFFSET])
            row = cur.fetchone()
            return [row[0], row[1]] if row else [None, None]
    return params
