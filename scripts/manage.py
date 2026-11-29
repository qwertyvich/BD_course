"""Применение версионных миграций и наполнение исходной базы."""

import argparse
import os

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from werkzeug.security import generate_password_hash

from app.db import ROOT


def connect_owner(dbname=None):
    return psycopg.connect(
        dbname=dbname, user="postgres", password=os.environ["OWNER_PASSWORD"], row_factory=dict_row
    )


def migrate(conn):
    with conn.transaction():
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_versions(name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        conn.execute("LOCK TABLE schema_versions IN EXCLUSIVE MODE")
        applied = {r["name"] for r in conn.execute("SELECT name FROM schema_versions")}
        for path in sorted((ROOT / "sql/migrations").glob("*.sql")):
            if path.name not in applied:
                conn.execute(path.read_text())
                conn.execute("INSERT INTO schema_versions(name) VALUES (%s)", (path.name,))
        if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname='store_app'").fetchone():
            conn.execute(
                sql.SQL("CREATE ROLE store_app LOGIN PASSWORD {}").format(
                    sql.Literal(os.environ["PGPASSWORD"])
                )
            )
        conn.execute((ROOT / "sql/privileges.sql").read_text())
    conn.commit()


def seed(conn):
    with conn.transaction():
        conn.execute("LOCK TABLE customers IN SHARE ROW EXCLUSIVE MODE")
        if conn.execute("SELECT 1 FROM customers LIMIT 1").fetchone():
            return
        conn.execute(
            "INSERT INTO customers(name,email,password_hash,role) VALUES (%s,%s,%s,'admin'),(%s,%s,%s,'buyer')",
            (
                "Руслан Салихов",
                "admin@tirazh.test",
                generate_password_hash(os.environ["ADMIN_PASSWORD"]),
                "Анна Миронова",
                "buyer@tirazh.test",
                generate_password_hash(os.environ["BUYER_PASSWORD"]),
            ),
        )
        conn.execute((ROOT / "sql/demo.sql").read_text())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["init", "migrate"])
    args = parser.parse_args()
    with connect_owner() as db:
        migrate(db)
        if args.command == "init":
            seed(db)
    print("Схема готова.")
