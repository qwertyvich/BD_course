"""Освобождение просроченных заказов небольшими порциями."""

import logging
import time
import psycopg
from app.db import connect, query_file


def expire_once():
    with connect() as conn:
        rows = conn.execute(
            query_file("expired_orders"),
            {"as_of": conn.execute("SELECT clock_timestamp() AS t").fetchone()["t"]},
        ).fetchall()
    for row in rows:
        try:
            with connect() as conn:
                conn.execute("SELECT set_config('store.actor','expiry',true)")
                conn.execute("SELECT close_order(%s,'expired')", (row["id"],))
        except psycopg.errors.RaiseException:
            continue  # Другой обработчик уже закрыл заказ.
    return len(rows)


if __name__ == "__main__":
    while True:
        try:
            count = expire_once()
        except psycopg.Error:
            logging.exception("Сбой связи при проверке срока резерва")
            count = 0
        time.sleep(1 if count == 100 else 15)
