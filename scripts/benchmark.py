"""Compare three UI queries in a disposable PostgreSQL database."""

import argparse
import json
import statistics
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from psycopg import sql

from scripts.manage import connect_owner, migrate

ROOT = Path(__file__).resolve().parents[1]
INDEX_MIGRATION = ROOT / "sql" / "migrations" / "004_indexes.sql"
INDEXES = (
    "idx_orders_customer_recent",
    "idx_orders_pending_expiry",
    "idx_audit_entity_recent",
)
QUERIES = {
    "customer_history": "История покупателя",
    "expired_orders": "Очередь истёкших резервов",
    "order_audit": "События одного заказа",
}


def load_sql(path):
    return path.read_text(encoding="utf-8")


def nodes(plan):
    yield plan
    for child in plan.get("Plans", []):
        yield from nodes(child)


def measure(conn, query, params, repetitions):
    statement = "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query
    # The ordinary execution both warms the cache and retains a reference result.
    result = conn.execute(query, params).fetchall()
    conn.execute(statement, params).fetchone()
    runs = []
    for _ in range(repetitions):
        row = conn.execute(statement, params).fetchone()
        runs.append(row["QUERY PLAN"][0])
    times = [run["Execution Time"] for run in runs]
    median = statistics.median(times)
    representative = min(runs, key=lambda run: abs(run["Execution Time"] - median))
    return result, {"median_ms": median, "times_ms": times, "plan": representative}


def populate(conn, row_count):
    # A fixed logical clock makes the expiry queue reproducible on any date.
    as_of = datetime(2026, 12, 4, 9, tzinfo=timezone.utc)
    conn.execute(
        """
        CREATE TEMP TABLE fixture ON COMMIT DROP AS
        SELECT i AS id, 1 + (i - 1) %% %(customers)s AS customer_id,
               1 + (i - 1) %% 3 AS product_id,
               %(as_of)s::timestamptz - interval '30 seconds' * (%(n)s - i) AS created,
               CASE WHEN i > %(n)s - 180 THEN 'pending'
                    WHEN i %% 20 = 0 THEN 'expired'
                    WHEN i %% 5 = 0 THEN 'cancelled'
                    ELSE 'paid' END AS final_state
        FROM generate_series(1, %(n)s) AS s(i)
        """,
        {"n": row_count, "customers": row_count // 50, "as_of": as_of},
    )
    conn.execute("ANALYZE fixture")
    conn.execute(load_sql(ROOT / "sql" / "benchmark_data.sql"))
    return {
        "customer_history": {"customer_id": 43},
        "expired_orders": {"as_of": as_of},
        "order_audit": {"order_id": row_count // 2},
    }


def run_benchmark(conn, row_count, repetitions):
    migrate(conn)
    print(f"Подготовка {row_count:,} заказов...".replace(",", " "), flush=True)
    params = populate(conn, row_count)
    conn.commit()
    conn.autocommit = True
    conn.execute("VACUUM (ANALYZE)")
    print("Измерение запросов до и после индексов...", flush=True)
    version = conn.execute("SELECT version() AS value").fetchone()["value"]
    settings = conn.execute(
        "SELECT name, setting, unit FROM pg_settings WHERE name IN "
        "('shared_buffers', 'work_mem', 'effective_cache_size', "
        "'max_parallel_workers_per_gather', 'random_page_cost') ORDER BY name"
    ).fetchall()
    counts = {}
    for table in (
        "customers",
        "services",
        "products",
        "batches",
        "codes",
        "orders",
        "items",
        "reservations",
        "payments",
        "issues",
        "audit_log",
    ):
        counts[table] = conn.execute(
            sql.SQL("SELECT count(*) AS n FROM {}").format(sql.Identifier(table))
        ).fetchone()["n"]
    distribution = conn.execute(
        "SELECT status, count(*) AS n FROM orders GROUP BY status ORDER BY status"
    ).fetchall()

    for index in INDEXES:
        conn.execute(sql.SQL("DROP INDEX {}").format(sql.Identifier(index)))
    reference = {}
    measurements = {}
    for phase in ("before", "after"):
        if phase == "after":
            conn.execute(load_sql(INDEX_MIGRATION))
        measurements[phase] = {}
        for key in QUERIES:
            query = load_sql(ROOT / "sql" / "queries" / (key + ".sql"))
            result, stats = measure(conn, query, params[key], repetitions)
            if phase == "before":
                reference[key] = result
            elif result != reference[key]:
                raise RuntimeError(f"Индекс изменил результат запроса {key}")
            stats["rows"] = len(result)
            measurements[phase][key] = stats
    sizes = {}
    for name in INDEXES:
        sizes[name] = conn.execute(
            "SELECT pg_relation_size(%s::regclass) AS bytes", (name,)
        ).fetchone()["bytes"]
    return {
        "postgresql": version,
        "measured_at": datetime.now(timezone.utc).isoformat(),
        "settings": settings,
        "counts": counts,
        "distribution": distribution,
        "parameters": params,
        "index_bytes": sizes,
        "measurements": measurements,
    }


def report(stats):
    runs = stats["measurements"]
    repetitions = len(runs["before"]["customer_history"]["times_ms"])
    lines = ["\nНабор данных (строк)"]
    counts = [f"{name}: {count:,}".replace(",", " ") for name, count in stats["counts"].items()]
    for i in range(0, len(counts), 3):
        lines.append(" | ".join(counts[i:i + 3]))
    lines.append("Состояния: " + " | ".join(
        f"{row['status']} {row['n']:,}".replace(",", " ")
        for row in stats["distribution"]
    ))
    lines.extend([
        "",
        f"Замеров: {repetitions}. Медиана Execution Time. Результаты совпадают.",
        f"{'Запрос':<18} {'Строк':>6} {'До, мс':>9} {'После, мс':>10} "
        f"{'hit/read до':>13} {'hit/read после':>15}",
    ])
    for key in QUERIES:
        before, after = runs["before"][key], runs["after"][key]
        old_plan = before["plan"]["Plan"]
        new_plan = after["plan"]["Plan"]
        old_buffers = f"{old_plan['Shared Hit Blocks']}/{old_plan['Shared Read Blocks']}"
        new_buffers = f"{new_plan['Shared Hit Blocks']}/{new_plan['Shared Read Blocks']}"
        lines.append(
            f"{key:<18} {after['rows']:>6} {before['median_ms']:>9.3f} "
            f"{after['median_ms']:>10.3f} {old_buffers:>13} {new_buffers:>15}"
        )
    lines.extend(["", "Планы выполнения:"])
    for key in QUERIES:
        lines.append(key)
        for phase, label in (("before", "  До:    "), ("after", "  После: ")):
            plan = runs[phase][key]["plan"]["Plan"]
            outline = " → ".join(
                node["Node Type"] + (f" ({node['Index Name']})" if "Index Name" in node else "")
                for node in nodes(plan)
            )
            lines.append(label + outline)
    lines.extend(["", "Размеры индексов (байт):"])
    for name, size in stats["index_bytes"].items():
        lines.append(f"{name:<28} {size:,}".replace(",", " "))
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=100_000, help="Количество заказов, от 100000")
    parser.add_argument(
        "--repetitions", type=int, default=7, help="Число повторов каждой фазы, от 3"
    )
    parser.add_argument("--output", type=Path, help="Каталог для results.json и README.md")
    args = parser.parse_args()
    if args.rows < 100_000 or args.repetitions < 3:
        parser.error("Нужно не менее 100000 заказов и 3 повторов")

    dbname = "fikus_bench_" + uuid4().hex[:16]
    with connect_owner("postgres") as admin:
        admin.autocommit = True
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
        try:
            with connect_owner(dbname) as conn:
                stats = run_benchmark(conn, args.rows, args.repetitions)
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(dbname)))
    body = report(stats)
    print(body)
    if args.output:
        args.output.mkdir(parents=True, exist_ok=True)
        (args.output / "README.md").write_text(body, encoding="utf-8")
        (args.output / "results.json").write_text(
            json.dumps(stats, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8"
        )


if __name__ == "__main__":
    main()
