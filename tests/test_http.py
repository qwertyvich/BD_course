"""Клиент FastAPI выполняет обычные GET/POST и использует формы сайта."""

from html.parser import HTMLParser
from fastapi.testclient import TestClient
import os
import secrets
import unittest
from unittest.mock import patch

from werkzeug.security import generate_password_hash

from scripts.manage import connect_owner
from support import temporary_database, value


class FormToken(HTMLParser):
    token = None

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "input" and values.get("name") == "csrf_token":
            self.token = values.get("value")


class WebTests(unittest.TestCase):
    def setUp(self):
        name = self.enterContext(temporary_database())
        self.enterContext(
            patch.dict(
                os.environ, {"PGDATABASE": name, "SESSION_SECRET": secrets.token_urlsafe(32)}
            )
        )
        from app.web import app

        self.admin, self.buyer, self.another = (
            self.enterContext(TestClient(app, follow_redirects=False)) for _ in range(3)
        )
        self.owner = self.enterContext(connect_owner(name))
        self.owner.autocommit = True
        self.password = secrets.token_urlsafe(16)
        self.owner.execute(
            """INSERT INTO customers(name,email,password_hash,role)
                           VALUES('Оператор','admin@test.ru',%s,'admin')""",
            (generate_password_hash(self.password),),
        )
        self.login_admin()

    def submit(self, client, form_page, action, **fields):
        page = client.get(form_page)
        self.assertEqual(200, page.status_code, form_page)
        parser = FormToken()
        parser.feed(page.text)
        self.assertIsNotNone(parser.token, "В форме отсутствует CSRF-токен: " + form_page)
        file = fields.pop("file", None)
        return client.post(
            action,
            data={**fields, "csrf_token": parser.token},
            files={"file": file} if file else None,
        )

    def login_admin(self):
        logged = self.submit(
            self.admin, "/login", "/login", email="admin@test.ru", password=self.password
        )
        self.assertEqual(302, logged.status_code)
        self.assertEqual("/admin", self.admin.get("/").headers["location"])
        self.assertEqual(200, self.admin.get("/admin").status_code)

    def register_buyer(self, browser, email):
        signed = self.submit(
            browser, "/register", "/register", name="Мария", email=email, password=self.password
        )
        self.assertEqual((302, "/shop"), (signed.status_code, signed.headers["location"]))

    def create_product(self):
        response = self.submit(
            self.admin, "/admin/catalog", "/admin/catalog/services", op="create", name="Ателье"
        )
        self.assertEqual(302, response.status_code)
        sid = value(self.owner, "SELECT id FROM services WHERE name='Ателье'")
        fields = dict(service_id=sid, nominal="1000", price="900", active="on")
        product = "/admin/catalog/products"
        self.assertEqual(
            302,
            self.submit(self.admin, "/admin/catalog", product, op="create", **fields).status_code,
        )
        pid = value(self.owner, "SELECT id FROM products WHERE service_id=%s", (sid,))
        return sid, pid, fields

    def import_csv(self, pid, content):
        return self.submit(
            self.admin,
            "/admin/inventory",
            "/admin/inventory",
            product_id=pid,
            label="Первая",
            file=("batch.csv", content.encode(), "text/csv"),
        )

    def test_catalog_crud_filters_and_pagination(self):
        sid, pid, fields = self.create_product()
        original = self.admin.get("/admin/catalog?q=Ателье")
        self.assertIn("Ателье", original.text)
        fields["price"] = "890"
        self.assertEqual(
            302,
            self.submit(
                self.admin,
                "/admin/catalog",
                "/admin/catalog/products",
                op="update",
                id=pid,
                **fields,
            ).status_code,
        )
        self.assertEqual(890, value(self.owner, "SELECT price FROM products WHERE id=%s", (pid,)))
        self.assertEqual(
            409,
            self.submit(
                self.admin, "/admin/catalog", "/admin/catalog/services", op="delete", id=sid
            ).status_code,
        )
        self.assertEqual(
            302,
            self.submit(
                self.admin, "/admin/catalog", "/admin/catalog/products", op="delete", id=pid
            ).status_code,
        )
        self.assertEqual(
            302,
            self.submit(
                self.admin,
                "/admin/catalog",
                "/admin/catalog/services",
                op="update",
                id=sid,
                name="Салон",
            ).status_code,
        )
        self.assertEqual(
            "Салон", value(self.owner, "SELECT name FROM services WHERE id=%s", (sid,))
        )
        self.assertEqual(
            302,
            self.submit(
                self.admin, "/admin/catalog", "/admin/catalog/services", op="delete", id=sid
            ).status_code,
        )
        self.assertEqual(0, value(self.owner, "SELECT count(*) FROM services"))
        # Шестнадцать уникальных партнёров дают две страницы каталога.
        self.owner.execute(
            """WITH s AS (INSERT INTO services(name)
                           SELECT 'Студия-'||lpad(i::text,2,'0') FROM generate_series(1,16)i RETURNING id)
                           INSERT INTO products(service_id,nominal,price) SELECT id,100,100 FROM s"""
        )
        self.register_buyer(self.buyer, "first@test.ru")
        first = self.buyer.get("/shop?sort=name").text
        second = self.buyer.get("/shop?sort=name&page=2").text
        filtered = self.buyer.get("/shop?q=Студия-10").text
        self.assertIn("Студия-01", first)
        self.assertNotIn("Студия-16", first)
        self.assertIn("Студия-16", second)
        self.assertNotIn("Студия-01", second)
        self.assertIn("Студия-10", filtered)
        self.assertNotIn("Студия-09", filtered)

    def test_sale_through_two_accounts_and_reports(self):
        _, pid, _ = self.create_product()
        self.assertEqual(302, self.import_csv(pid, "code\nSHOP-100\nSHOP-200\n").status_code)
        self.assertEqual(400, self.import_csv(pid, "code\nSHOP-300\nSHOP-300\n").status_code)
        self.assertEqual(409, self.import_csv(pid, "code\nSHOP-300\nSHOP-100\n").status_code)
        self.assertEqual(2, value(self.owner, "SELECT count(*) FROM codes"))
        self.register_buyer(self.buyer, "first@test.ru")
        self.register_buyer(self.another, "other@test.ru")
        response = self.submit(self.buyer, "/shop", "/orders/new", **{f"qty_{pid}": "1"})
        self.assertEqual(302, response.status_code)
        overview = self.admin.get("/admin")
        self.assertIn("Состояние склада", overview.text)
        self.assertEqual(
            {"available": 1, "reserved": 1, "sold": 0}, overview.context["inventory_mix"]
        )
        detail = response.headers["location"]
        self.assertNotIn("SHOP-100", self.buyer.get(detail).text)
        self.assertEqual(404, self.another.get(detail).status_code)
        self.assertEqual(404, self.submit(self.another, "/orders", detail + "/cancel").status_code)
        self.assertEqual(403, self.buyer.get("/admin").status_code)
        admin_detail = "/admin" + detail
        self.assertEqual(
            409,
            self.submit(
                self.admin, admin_detail, admin_detail + "/confirm", amount="899"
            ).status_code,
        )
        self.assertEqual(
            302,
            self.submit(
                self.admin, admin_detail, admin_detail + "/confirm", amount="900"
            ).status_code,
        )
        self.assertEqual(
            {"available": 1, "reserved": 0, "sold": 1},
            self.admin.get("/admin").context["inventory_mix"],
        )
        self.assertIn("SHOP-100", self.buyer.get(detail).text)
        self.assertNotIn("SHOP-100", self.admin.get(admin_detail).text)
        self.assertEqual(404, self.another.get(detail).status_code)
        self.assertEqual(
            302, self.submit(self.admin, "/admin/reports", "/admin/reports/refresh").status_code
        )
        self.assertEqual(900, value(self.owner, "SELECT sum(revenue) FROM daily_sales"))
        for url in (
            "/admin/orders?status=paid&sort=total",
            "/admin/audit",
            "/admin/audit?order=1",
            "/admin/inventory",
            "/admin/reports?report=ranking",
            "/admin/reports?report=dynamics",
            "/admin/reports?report=inactive_buyers",
            "/admin/reports?report=expired_orders",
            "/admin/reports?report=fulfillment",
            "/admin/reports?report=repeat_buyers",
            "/admin/reports?report=stock",
            "/admin",
        ):
            with self.subTest(url=url):
                self.assertEqual(200, self.admin.get(url).status_code)
        second = self.submit(self.buyer, "/shop", "/orders/new", **{f"qty_{pid}": "1"}).headers[
            "location"
        ]
        self.assertEqual(302, self.submit(self.buyer, second, second + "/cancel").status_code)
        self.assertEqual(1, value(self.owner, "SELECT available FROM v_stock WHERE id=%s", (pid,)))

    def test_login_logout_and_missing_form_token(self):
        self.assertEqual(400, self.admin.post("/logout").status_code)
        self.assertEqual(302, self.submit(self.admin, "/admin", "/logout").status_code)
        self.assertEqual("/login", self.admin.get("/admin").headers["location"])
        bad = self.submit(
            self.admin, "/login", "/login", email="admin@test.ru", password="incorrect"
        )
        self.assertEqual(401, bad.status_code)
        self.login_admin()
