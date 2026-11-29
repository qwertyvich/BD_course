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
    as_of = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)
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
    params = populate(conn, row_count)
    conn.commit()
    conn.autocommit = True
    conn.execute("VACUUM (ANALYZE)")
    version = conn.execute("SELECT version() AS value").fetchone()["value"]
    settings = conn.execute(
        "SELECT name, setting, unit FROM pg_settings WHERE name IN "
        "('shared_buffers', 'work_mem', 'effective_cache_size', "
        "'max_parallel_workers_per_gather', 'random_page_cost') ORDER BY name"
    ).fetchall()
    counts = {}
    for table in (
        "customers",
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
    lines = [
        "# Исследование планов PostgreSQL",
        "",
        "Каждый эксперимент создаёт отдельную базу, применяет миграции приложения и "
        "загружает одни и те же записи для обоих замеров. Статистика таблиц собрана "
        "командой VACUUM (ANALYZE). Ограничения и их индексы действуют в обоих вариантах. "
        "Между вариантами меняются только три индекса миграции 004.",
        "",
        stats["postgresql"],
        "",
        "В генераторе один заказ содержит один сертификат. На каждый заказ создаются позиция и резерв, "
        "оплаченным заказам соответствуют платёж и выдача. Триггеры формируют журнал при загрузке. "
        "Модельная очередь включает 180 последних заказов в ожидании, часть из них уже достигла срока. "
        "Срез зафиксирован на 29 ноября 2026 г., 12:00 UTC. Это делает состав очереди независимым от часов компьютера.",
        "",
        "Количество записей по таблицам",
        "",
        "| Таблица | Строк |",
        "| --- | ---: |",
        *[f"| {key} | {value:,} |".replace(",", " ") for key, value in stats["counts"].items()],
        "",
        "Состояния заказов",
        "",
        *[f"- {row['status']} — {row['n']}." for row in stats["distribution"]],
        "",
        "После прогрева измеряется только Execution Time из EXPLAIN (ANALYZE, BUFFERS). "
        f"Для каждой пары «запрос и фаза» выполнено {len(runs['before']['customer_history']['times_ms'])} повторов. "
        "В таблице приведены их медианы. Сравнение строк до и после индексирования "
        "проверяется программно. Для каждой медианы сохранён ближайший по времени полный план. "
        "Shared Hit Blocks учитывает обращения к блокам в разделяемом буферном кеше. "
        "Значения взяты у корневого узла и включают потомков.",
        "",
        "| Запрос | Строк выдано | До, мс | После, мс | До, hit / read | После, hit / read |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for key, title in QUERIES.items():
        base, indexed = runs["before"][key], runs["after"][key]

        def buffers(entry):
            root = entry["plan"]["Plan"]
            return f"{root['Shared Hit Blocks']} / {root['Shared Read Blocks']}"

        lines.append(
            f"| {title} | {indexed['rows']} | {base['median_ms']:.3f} | "
            f"{indexed['median_ms']:.3f} | {buffers(base)} | {buffers(indexed)} |"
        )
    lines.extend(["", "## Характер планов", ""])
    for key, title in QUERIES.items():
        outlines = []
        for phase in ("before", "after"):
            tree = runs[phase][key]["plan"]["Plan"]
            outlines.append(
                " → ".join(
                    node["Node Type"]
                    + (" (" + node["Index Name"] + ")" if "Index Name" in node else "")
                    for node in nodes(tree)
                )
            )
        lines.append(f"- **{title}.** До индексирования — {outlines[0]}. После — {outlines[1]}.")
    lines.extend(
        [
            "",
            "Для истории клиента составной ключ сразу задаёт диапазон его покупок и нужный порядок по времени и идентификатору. "
            "Чтение заканчивается после 25 строк. Частичный индекс очереди содержит только ожидающие заказы. "
            "Внутри него граница срока отсекает будущие резервы. Ключ аудита позволяет перейти к событиям "
            "конкретной сущности и прочесть их в порядке убывания номера, сохранив ограничение LIMIT.",
            "",
            "## Цена индексов и границы измерения",
            "",
            "| Индекс | Размер, байт |",
            "| --- | ---: |",
            *[f"| {name} | {size} |" for name, size in stats["index_bytes"].items()],
            "",
            "Добавление заказа изменяет дерево истории клиента. Ожидающий заказ требует также записи в частичном индексе. "
            "При завершении ожидания старая версия записи этого индекса подлежит очистке VACUUM. "
            "Каждая запись журнала увеличивает дерево аудита. Эти операции создают нагрузку на запись и WAL. "
            "Размеры оценены через pg_relation_size. Запросы выполнены последовательно одним клиентским подключением. "
            "Планировщик мог задействовать параллельные серверные процессы. Перед каждой серией запрос прогревался. "
            "Поле read показывает загрузку в буферы PostgreSQL, в том числе из кеша операционной системы. "
            "Абсолютное время зависит от машины, распределения данных и параллельной нагрузки.",
            "",
            "## Воспроизведение",
            "",
            "В корне настроенного проекта запустите PostgreSQL и соберите образ приложения по инструкции README. "
            "Чтобы увидеть таблицу в терминале, выполните команду",
            "",
            "```sh",
            "docker compose run --rm init python -m scripts.benchmark --rows 100000",
            "```",
            "",
            "Для сохранения отчёта и сырых планов в новом каталоге на Mac выполните",
            "",
            "```sh",
            "mkdir -p benchmark-result",
            "bench_run=$(docker compose run -d init python -m scripts.benchmark --rows 100000 --output /tmp/measurement)",
            'docker logs --follow "$bench_run"',
            'docker cp "$bench_run:/tmp/measurement/." benchmark-result/',
            'docker rm "$bench_run"',
            "```",
            "",
            "Измерительная БД получает случайное имя и удаляется при выходе из эксперимента. "
            "Параметр --rows меняет размер выборки, --repetitions задаёт количество повторов.",
            "",
            "Файл results.json содержит параметры запросов, настройки планировщика, все времена и шесть планов. "
            "Порядок величин и выбор узлов можно перепроверить повторным запуском.",
            "",
        ]
    )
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

    dbname = "tirazh_bench_" + uuid4().hex[:16]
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
