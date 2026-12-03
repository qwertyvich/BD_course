"""Проверки учётного журнала и операций с ручным подтверждением перевода."""
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from unittest.mock import patch
import os

from psycopg import errors
from app.db import connect
from scripts.expiry import expire_once
from scripts.manage import connect_owner
from support import temporary_database, make_fixture, value, load_codes, place, pay


class WalletTests(unittest.TestCase):
    def setUp(self):
        self.name = self.enterContext(temporary_database())
        self.buyers, self.products = make_fixture(self.name)
        self.app = self.enterContext(connect(self.name))
        self.owner = self.enterContext(connect_owner(self.name))
        self.app.autocommit = self.owner.autocommit = True
        self.card = value(self.app, "INSERT INTO payment_cards(label,bank,recipient,number) VALUES('Тест','Банк','Магазин','0000000000000000') RETURNING id")

    def balance(self):
        return value(self.app, "SELECT balance FROM v_wallet_balances WHERE customer_id=%s", (self.buyers[0],))

    def credit(self, amount):
        tid = value(self.app, "SELECT create_topup(%s,%s)", (self.buyers[0], amount))
        self.app.execute("SELECT confirm_topup(%s,%s)", (tid, amount))
        return tid

    def test_credit_exact_amount_once_and_card_history(self):
        tid = value(self.app, "SELECT create_topup(%s,300)", (self.buyers[0],))
        self.app.execute("SELECT submit_topup(%s)", (tid,))
        with self.assertRaises(errors.RaiseException):
            self.app.execute("SELECT confirm_topup(%s,299)", (tid,))
        self.assertEqual(0, self.balance())
        self.app.execute("SELECT confirm_topup(%s,300)", (tid,))
        with self.assertRaises(errors.RaiseException):
            self.app.execute("SELECT confirm_topup(%s,300)", (tid,))
        self.assertEqual(300, self.balance())
        self.assertEqual(1, value(self.app, "SELECT count(*) FROM wallet_entries"))
        with self.assertRaises(errors.RaiseException):
            self.app.execute("UPDATE payment_cards SET number='1111111111111111' WHERE id=%s", (self.card,))
        with self.assertRaises(errors.ForeignKeyViolation):
            self.app.execute("DELETE FROM payment_cards WHERE id=%s", (self.card,))
        self.app.execute("UPDATE payment_cards SET active=false WHERE id=%s", (self.card,))
        self.assertEqual(300, self.balance())
        with self.assertRaises(errors.RaiseException):
            value(self.app, "SELECT create_topup(%s,100)", (self.buyers[0],))

    def test_wallet_sale_and_insufficient_funds_are_atomic(self):
        p, buyer = self.products[0], self.buyers[0]
        load_codes(self.app, p, "WALLET-ONE", "WALLET-TWO")
        self.credit(150)
        first = place(self.app, buyer, [p])
        self.app.execute("SELECT pay_from_wallet(%s,%s)", (first, buyer))
        self.assertEqual(50, self.balance())
        self.assertEqual("wallet", value(self.app, "SELECT method FROM payments WHERE order_id=%s", (first,)))
        self.assertEqual("WALLET-ONE", value(self.app, "SELECT token FROM buyer_codes(%s,%s)", (first, buyer)))
        with self.assertRaises(errors.RaiseException):
            self.app.execute("SELECT pay_from_wallet(%s,%s)", (first, buyer))
        second = place(self.app, buyer, [p])
        with self.assertRaisesRegex(errors.RaiseException, "Недостаточно"):
            self.app.execute("SELECT pay_from_wallet(%s,%s)", (second, buyer))
        self.assertEqual(50, self.balance())
        self.assertEqual("pending", value(self.app, "SELECT status FROM orders WHERE id=%s", (second,)))
        self.assertEqual(2, value(self.app, "SELECT count(*) FROM wallet_entries"))
        for statement in ("INSERT INTO wallet_entries(customer_id,amount) VALUES(1,100)", "UPDATE wallet_entries SET amount=999", "SELECT fulfill_order(1,1,'card')"):
            with self.subTest(statement=statement), self.assertRaises(errors.InsufficientPrivilege):
                self.app.execute(statement)

    def test_issue_failure_restores_wallet_balance_and_order(self):
        load_codes(self.app, self.products[0], "WALLET-ROLLBACK")
        self.credit(100)
        oid = place(self.app, self.buyers[0], self.products[:1])
        self.owner.execute("""CREATE FUNCTION fail_wallet_issue() RETURNS trigger LANGUAGE plpgsql AS $$
          BEGIN RAISE EXCEPTION 'Отказ выдачи'; END $$;
          CREATE TRIGGER fail_wallet BEFORE INSERT ON issues FOR EACH ROW EXECUTE FUNCTION fail_wallet_issue()""")
        before = value(self.app, "SELECT count(*) FROM audit_log")
        with self.assertRaisesRegex(errors.RaiseException, "Отказ выдачи"):
            self.app.execute("SELECT pay_from_wallet(%s,%s)", (oid, self.buyers[0]))
        self.assertEqual(100, self.balance())
        self.assertEqual(1, value(self.app, "SELECT count(*) FROM wallet_entries"))
        self.assertEqual(0, value(self.app, "SELECT count(*) FROM payments"))
        self.assertEqual(before, value(self.app, "SELECT count(*) FROM audit_log"))

    def test_submitted_payment_keeps_reserve_until_admin_decides(self):
        load_codes(self.app, self.products[0], "REVIEW-CODE")
        oid = place(self.app, self.buyers[0], self.products[:1])
        self.app.execute("SELECT prepare_transfer(%s)", (oid,))
        self.app.execute("SELECT submit_order_payment(%s)", (oid,))
        self.owner.execute("UPDATE orders SET created_at=now()-interval '1 hour',expires_at=now()-interval '30 minutes',submitted_at=now()-interval '45 minutes' WHERE id=%s", (oid,))
        with patch.dict(os.environ, {"PGDATABASE": self.name}):
            self.assertEqual(0, expire_once())
        with self.assertRaises(errors.RaiseException):
            self.app.execute("SELECT close_order(%s,'cancelled')", (oid,))
        pay(self.app, oid, 100)
        self.assertEqual("paid", value(self.app, "SELECT status FROM orders WHERE id=%s", (oid,)))

    def test_rejection_releases_stock_without_money_or_issue(self):
        load_codes(self.app, self.products[0], "REJECT-CODE")
        oid = place(self.app, self.buyers[0], self.products[:1])
        self.app.execute("SELECT prepare_transfer(%s)", (oid,))
        self.app.execute("SELECT submit_order_payment(%s)", (oid,))
        self.app.execute("SELECT reject_order_payment(%s)", (oid,))
        self.assertEqual("cancelled", value(self.app, "SELECT status FROM orders WHERE id=%s", (oid,)))
        self.assertEqual(1, value(self.app, "SELECT available FROM v_stock WHERE id=%s", (self.products[0],)))
        self.assertEqual(0, value(self.app, "SELECT count(*) FROM payments"))
        tid = value(self.app, "SELECT create_topup(%s,100)", (self.buyers[0],))
        self.app.execute("SELECT reject_topup(%s)", (tid,))
        with self.assertRaises(errors.RaiseException):
            self.app.execute("SELECT confirm_topup(%s,100)", (tid,))
        self.assertEqual(0, self.balance())

    def test_two_wallet_payments_cannot_spend_same_credit(self):
        load_codes(self.app, self.products[0], "RACE-ONE", "RACE-TWO")
        self.credit(100)
        a = place(self.app, self.buyers[0], self.products[:1])
        b = place(self.app, self.buyers[0], self.products[:1])
        with connect(self.name) as first, connect(self.name) as second:
            first.execute("SELECT pay_from_wallet(%s,%s)", (a, self.buyers[0]))
            second.execute("SET LOCAL lock_timeout='8s'")
            with ThreadPoolExecutor(max_workers=1) as pool:
                waiting = pool.submit(second.execute, "SELECT pay_from_wallet(%s,%s)", (b, self.buyers[0]))
                try:
                    limit = time.monotonic() + 5
                    while time.monotonic() < limit:
                        if first.info.backend_pid in value(self.owner, "SELECT pg_blocking_pids(%s)", (second.info.backend_pid,)):
                            break
                        time.sleep(.025)
                    else:
                        self.fail("Второе списание не ожидало блокировку покупателя")
                finally:
                    first.commit()
                with self.assertRaisesRegex(errors.RaiseException, "Недостаточно"):
                    waiting.result(timeout=8)
                second.rollback()
        self.assertEqual(0, self.balance())
        self.assertEqual(1, value(self.app, "SELECT count(*) FROM payments"))
        self.assertEqual(Decimal('-100'), value(self.app, "SELECT sum(amount) FROM wallet_entries WHERE order_id IS NOT NULL"))
