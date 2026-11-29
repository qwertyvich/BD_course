"""Стенд для испытаний. Каждая база имеет случайное имя и живёт один тест."""

from contextlib import contextmanager
import uuid

from psycopg import sql

from app.db import connect
from scripts.manage import connect_owner, migrate


@contextmanager
def temporary_database(*, migrated=True):
    name = "tirazh_test_" + uuid.uuid4().hex
    with connect_owner("postgres") as manager:
        manager.autocommit = True
        ident = sql.Identifier(name)
        manager.execute(sql.SQL("CREATE DATABASE {}").format(ident))
        try:
            if migrated:
                with connect_owner(name) as owner:
                    migrate(owner)
            yield name
        finally:
            manager.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(ident))


def value(conn, statement, params=()):
    return next(iter(conn.execute(statement, params).fetchone().values()))


def place(conn, buyer, products):
    return value(conn, "SELECT place_order(%s,%s::bigint[])", (buyer, products))


def pay(conn, order, amount):
    conn.execute("SELECT confirm_order(%s,%s)", (order, amount))


def load_codes(conn, product, *tokens):
    return value(
        conn, "SELECT import_codes(%s,'Контрольная партия',%s::text[])", (product, list(tokens))
    )


def make_fixture(dbname):
    with connect(dbname) as app:
        buyers = [
            value(app, "SELECT register_buyer(%s,%s,'disabled')", (name, mail))
            for name, mail in (("Анна", "anna@test.ru"), ("Борис", "boris@test.ru"))
        ]
        service = value(app, "INSERT INTO services(name) VALUES ('Книга') RETURNING id")
        products = [
            value(
                app,
                "INSERT INTO products(service_id, nominal, price) VALUES (%s,%s,%s) RETURNING id",
                (service, nominal, nominal),
            )
            for nominal in (100, 200, 300)
        ]
    return buyers, products
