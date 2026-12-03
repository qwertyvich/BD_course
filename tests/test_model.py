import time
import unittest
from concurrent.futures import ThreadPoolExecutor
import os
from unittest.mock import patch

from psycopg import errors

from app.db import ROOT, connect, query_file
from scripts.manage import connect_owner, migrate, seed
from scripts.expiry import expire_once
from support import temporary_database, value, place, pay, load_codes, make_fixture


class MigrationTest(unittest.TestCase):
    def test_existing_order_survives_deadline_migration_and_second_run(self):
        with temporary_database(migrated=False) as name, connect_owner(name) as owner:
            initial = ROOT / "sql/migrations/001_model.sql"
            owner.execute(initial.read_text())
            owner.execute(
                "CREATE TABLE schema_versions(name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
            )
            owner.execute("INSERT INTO schema_versions(name) VALUES (%s)", (initial.name,))
            buyer = value(
                owner,
                "INSERT INTO customers(name,email,password_hash) VALUES('Пётр','p@test.ru','disabled') RETURNING id",
            )
            oid = value(
                owner,
                """INSERT INTO orders(customer_id, created_at)
                        VALUES (%s,'2025-01-15 09:45:00+03') RETURNING id""",
                (buyer,),
            )
            owner.commit()
            migrate(owner)
            migrate(owner)
            row = owner.execute(
                """SELECT customer_id, created_at, expires_at,
                                status FROM orders WHERE id=%s""",
                (oid,),
            ).fetchone()
            self.assertEqual(buyer, row["customer_id"])
            self.assertEqual("pending", row["status"])
            self.assertEqual("2025-01-15 09:45", row["created_at"].strftime("%Y-%m-%d %H:%M"))
            self.assertEqual(1800, (row["expires_at"] - row["created_at"]).total_seconds())
            self.assertEqual(1, value(owner, "SELECT count(*) FROM orders"))

    def test_demo_seed_is_repeatable_and_has_four_order_states(self):
        with temporary_database() as name, connect_owner(name) as owner:
            seed(owner)
            operational = ("codes", "orders", "items", "reservations", "payments", "issues")

            def counts():
                return tuple(value(owner, "SELECT count(*) FROM " + table) for table in operational)

            before = counts()
            self.assertGreaterEqual(sum(before), 1000)
            self.assertEqual(
                {"pending", "paid", "cancelled", "expired"},
                {r["status"] for r in owner.execute("SELECT DISTINCT status FROM orders")},
            )
            seed(owner)
            self.assertEqual(before, counts())


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.name = self.enterContext(temporary_database())
        self.buyers, self.products = make_fixture(self.name)
        self.app = self.enterContext(connect(self.name))
        self.owner = self.enterContext(connect_owner(self.name))
        self.app.autocommit = True
        self.owner.autocommit = True

    def counts(self):
        return tuple(
            value(self.owner, "SELECT count(*) FROM " + table)
            for table in ("orders", "items", "reservations", "payments", "issues", "audit_log")
        )

    def test_catalog_crud_and_restricted_role(self):
        app = self.app
        self.assertEqual("store_app", value(app, "SELECT current_user"))
        sid = value(app, "INSERT INTO services(name) VALUES ('Кино') RETURNING id")
        pid = value(
            app,
            """INSERT INTO products(service_id,nominal,price) VALUES(%s,100,90)
                        RETURNING id""",
            (sid,),
        )
        app.execute("UPDATE products SET price=80 WHERE id=%s", (pid,))
        self.assertEqual(80, value(app, "SELECT price FROM v_stock WHERE id=%s", (pid,)))
        with self.assertRaises(errors.CheckViolation):
            app.execute("UPDATE products SET price=0 WHERE id=%s", (pid,))
        with self.assertRaises(errors.ForeignKeyViolation):
            app.execute("DELETE FROM services WHERE id=%s", (sid,))
        app.execute("DELETE FROM products WHERE id=%s", (pid,))
        app.execute("DELETE FROM services WHERE id=%s", (sid,))
        self.assertEqual(0, value(app, "SELECT count(*) FROM services WHERE id=%s", (sid,)))
        for statement in (
            "SELECT token FROM codes",
            "UPDATE orders SET status='paid'",
            "DELETE FROM audit_log",
            "CREATE TABLE public.foreign_table(i int)",
        ):
            with self.subTest(statement=statement), self.assertRaises(errors.InsufficientPrivilege):
                app.execute(statement)

    def test_import_is_atomic_for_duplicate_or_bad_format(self):
        product = self.products[0]
        load_codes(self.app, product, "TEST-100", "TEST-200")
        for codes, error in [
            (("TEST-300", "TEST-100"), errors.UniqueViolation),
            (("TEST-400", "!"), errors.CheckViolation),
        ]:
            with self.subTest(codes=codes), self.assertRaises(error):
                load_codes(self.app, product, *codes)
        self.assertEqual(1, value(self.owner, "SELECT count(*) FROM batches"))
        self.assertEqual(2, value(self.owner, "SELECT count(*) FROM codes"))

    def test_shortage_after_first_line_rolls_back_every_write(self):
        load_codes(self.app, self.products[0], "TEST-100")
        with self.assertRaisesRegex(errors.RaiseException, "Недостаточно"):
            place(self.app, self.buyers[0], self.products[:2])
        self.assertEqual((0, 0, 0, 0, 0, 0), self.counts())
        self.assertEqual(
            1, value(self.app, "SELECT available FROM v_stock WHERE id=%s", (self.products[0],))
        )

    def test_paid_order_snapshot_visibility_and_audit(self):
        product, buyer = self.products[0], self.buyers[0]
        load_codes(self.app, product, "TEST-100", "TEST-200")
        self.app.execute("SELECT set_config('store.actor','test-buyer',false)")
        oid = place(self.app, buyer, [product, product])
        self.assertEqual(
            [], self.app.execute("SELECT * FROM buyer_codes(%s,%s)", (oid, buyer)).fetchall()
        )
        self.app.execute("UPDATE products SET price=120 WHERE id=%s", (product,))
        with self.assertRaises(errors.RaiseException):
            self.app.execute("UPDATE products SET nominal=400 WHERE id=%s", (product,))
        with self.assertRaises(errors.RaiseException):
            pay(self.app, oid, 199)
        pay(self.app, oid, 200)
        with self.assertRaises(errors.RaiseException):
            pay(self.app, oid, 200)
        with self.assertRaises(errors.RaiseException):
            self.app.execute("SELECT close_order(%s,'cancelled')", (oid,))
        issued = self.app.execute(
            "SELECT token FROM buyer_codes(%s,%s) ORDER BY item_id", (oid, buyer)
        ).fetchall()
        self.assertEqual(["TEST-100", "TEST-200"], [r["token"] for r in issued])
        self.assertEqual(
            [],
            self.app.execute("SELECT * FROM buyer_codes(%s,%s)", (oid, self.buyers[1])).fetchall(),
        )
        self.assertEqual((1, 2, 2, 1, 2, 3), self.counts())
        audit = self.app.execute(query_file("order_audit"), {"order_id": oid}).fetchall()
        self.assertEqual(
            ("UPDATE", "pending", "paid", "test-buyer"),
            (
                audit[0]["action"],
                audit[0]["old_data"]["status"],
                audit[0]["new_data"]["status"],
                audit[0]["actor"],
            ),
        )
        payment_event = self.app.execute(
            "SELECT * FROM audit_log WHERE entity='payments'"
        ).fetchone()
        self.assertEqual(
            ("INSERT", oid, 200),
            (
                payment_event["action"],
                payment_event["entity_id"],
                payment_event["new_data"]["amount"],
            ),
        )

    def test_issuance_failure_after_payment_rolls_back_payment_and_audit(self):
        load_codes(self.app, self.products[0], "TEST-100")
        oid = place(self.app, self.buyers[0], self.products[:1])
        before = self.counts()
        # Тестовый отказ возможен только если INSERT payments ранее выполнился.
        self.owner.execute(
            """CREATE FUNCTION fail_test_issue() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
              IF EXISTS (SELECT FROM payments) THEN RAISE EXCEPTION 'Контрольный отказ после оплаты'; END IF;
              RETURN NEW;
            END $$;
            CREATE TRIGGER test_fail BEFORE INSERT ON issues FOR EACH ROW EXECUTE FUNCTION fail_test_issue()"""
        )
        with self.assertRaisesRegex(errors.RaiseException, "Контрольный отказ после оплаты"):
            pay(self.app, oid, 100)
        self.assertEqual(before, self.counts())
        self.assertEqual(
            "pending", value(self.app, "SELECT status FROM orders WHERE id=%s", (oid,))
        )
        self.owner.execute("DROP TRIGGER test_fail ON issues")
        pay(self.app, oid, 100)
        self.assertEqual((1, 1, 1, 1, 1, 3), self.counts())

    def test_cancellation_and_expiry_preserve_history_and_release_stock(self):
        p = self.products[0]
        load_codes(self.app, p, "TEST-100")
        a = place(self.app, self.buyers[0], [p])
        with self.assertRaises(errors.RaiseException):
            self.app.execute("SELECT close_order(%s,'expired')", (a,))
        self.app.execute("SELECT close_order(%s,'cancelled')", (a,))
        b = place(self.app, self.buyers[1], [p])
        self.owner.execute(
            """UPDATE orders SET created_at=now()-interval '32 minutes',
                           expires_at=now()-interval '2 minutes' WHERE id=%s""",
            (b,),
        )
        with self.assertRaises(errors.RaiseException):
            pay(self.app, b, 100)
        as_of = value(self.owner, "SELECT now()")
        self.assertEqual(
            [b], [r["id"] for r in self.app.execute(query_file("expired_orders"), {"as_of": as_of})]
        )
        with patch.dict(os.environ, {"PGDATABASE": self.name}):
            self.assertEqual(1, expire_once())
            self.assertEqual(0, expire_once())
        self.assertEqual("expired", value(self.app, "SELECT status FROM orders WHERE id=%s", (b,)))
        self.assertEqual(1, value(self.app, "SELECT available FROM v_stock WHERE id=%s", (p,)))
        self.assertEqual(
            2, value(self.owner, "SELECT count(*) FROM reservations WHERE released_at IS NOT NULL")
        )

    def test_trigger_rejects_issued_release_and_mismatched_code(self):
        p, q = self.products[:2]
        load_codes(self.app, p, "TEST-100")
        load_codes(self.app, q, "TEST-200")
        oid = place(self.app, self.buyers[0], [p])
        with self.assertRaises(errors.RaiseException):
            self.owner.execute("INSERT INTO issues(reservation_id) SELECT id FROM reservations")
        with self.assertRaises(errors.RaiseException):
            with self.owner.transaction():
                self.owner.execute("DELETE FROM reservations")
                self.owner.execute("""INSERT INTO reservations(item_id,code_id)
                    SELECT i.id,c.id FROM items i CROSS JOIN codes c WHERE c.token='TEST-200'""")
        pay(self.app, oid, 100)
        with self.assertRaises(errors.RaiseException):
            self.owner.execute("UPDATE reservations SET released_at=now()")

    def test_analytical_reports_on_known_fixture(self):
        p, q, empty = self.products
        anna, _ = self.buyers
        load_codes(self.app, p, "TEST-101", "TEST-102", "TEST-103")
        load_codes(self.app, q, "TEST-201")
        pay(self.app, place(self.app, anna, [p, p]), 200)
        pay(self.app, place(self.app, anna, [q]), 200)
        stock = {
            r["nominal"]: (r["available"], r["reserved"], r["sold"])
            for r in self.app.execute(query_file("stock"))
        }
        self.assertEqual({100: (1, 0, 2), 200: (0, 0, 1), 300: (0, 0, 0)}, stock)
        ranks = [
            (r["position"], r["nominal"], r["units"], r["revenue"], r["share"])
            for r in self.app.execute(query_file("ranking"))
        ]
        self.assertEqual([(1, 100, 2, 200, 50), (1, 200, 1, 200, 50)], ranks)
        repeat = self.app.execute(query_file("repeat_buyers")).fetchall()
        self.assertEqual(
            [("Анна", 2, 400)], [(r["name"], r["purchases"], r["revenue"]) for r in repeat]
        )
        self.assertEqual(
            ["Борис"], [r["name"] for r in self.app.execute(query_file("inactive_buyers"))]
        )
        self.assertEqual(0, value(self.app, "SELECT count(*) FROM daily_sales"))
        self.app.execute("SELECT refresh_sales()")
        days = self.app.execute(query_file("dynamics")).fetchall()
        self.assertEqual(14, len(days))
        self.assertEqual(
            [(0, 0, 0)] * 13 + [(400, 2, 400)],
            [(d["revenue"], d["paid"], d["delta"]) for d in days],
        )


class ConcurrencyTests(unittest.TestCase):
    def race(self, reverse=False, commit_winner=True):
        with temporary_database() as name:
            buyers, products = make_fixture(name)
            if reverse:
                buyers.reverse()
            p = products[0]
            with connect(name) as first, connect(name) as second:
                load_codes(first, p, "LAST-CODE")
                first.commit()
                # Наивная клиентская проверка обоим обещает последний код.
                for conn in (first, second):
                    self.assertEqual(
                        1, value(conn, "SELECT available FROM v_stock WHERE id=%s", (p,))
                    )
                first_order = place(first, buyers[0], [p])
                second.execute("SET LOCAL lock_timeout='8s'")
                with ThreadPoolExecutor(max_workers=1) as pool:
                    waiting = pool.submit(place, second, buyers[1], [p])
                    try:
                        limit = time.monotonic() + 5
                        while time.monotonic() < limit:
                            blockers = value(
                                first, "SELECT pg_blocking_pids(%s)", (second.info.backend_pid,)
                            )
                            if first.info.backend_pid in blockers:
                                break
                            time.sleep(0.025)
                        else:
                            self.fail("PostgreSQL не зарегистрировал ожидающую транзакцию")
                    finally:
                        if commit_winner:
                            first.commit()
                        else:
                            first.rollback()
                    if commit_winner:
                        with self.assertRaisesRegex(errors.RaiseException, "Недостаточно"):
                            waiting.result(timeout=8)
                        second.rollback()
                        buyer, expected_order = buyers[0], first_order
                    else:
                        expected_order = waiting.result(timeout=8)
                        second.commit()
                        buyer = buyers[1]
                orders = first.execute("SELECT id,customer_id FROM orders").fetchall()
                self.assertEqual([{"id": expected_order, "customer_id": buyer}], orders)
                self.assertEqual(1, value(first, "SELECT reserved FROM v_stock WHERE id=%s", (p,)))

    def test_last_code_buyer_a_first(self):
        self.race()

    def test_last_code_buyer_b_first(self):
        self.race(reverse=True)

    def test_last_code_first_rolls_back(self):
        self.race(commit_winner=False)

    def test_lock_timeout_rolls_back_and_connection_can_retry(self):
        """Долгое ожидание даёт 55P03; после отката можно выполнить новую покупку."""
        with temporary_database() as name:
            buyers, products = make_fixture(name)
            with connect(name) as first, connect(name) as second:
                load_codes(first, products[0], "TIMEOUT-CODE")
                first.commit()
                place(first, buyers[0], [products[0]])
                second.execute("SET LOCAL lock_timeout = '100ms'")
                with self.assertRaises(errors.LockNotAvailable) as caught:
                    place(second, buyers[1], [products[0]])
                self.assertEqual("55P03", caught.exception.sqlstate)
                second.rollback()
                first.rollback()
                oid = place(second, buyers[1], [products[0]])
                second.commit()
                self.assertEqual(1, value(first, "SELECT count(*) FROM orders"))
                self.assertEqual(buyers[1], value(first, "SELECT customer_id FROM orders WHERE id=%s", (oid,)))
