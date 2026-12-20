"""Клиент FastAPI выполняет обычные GET/POST и использует формы сайта."""

from html.parser import HTMLParser
from fastapi.testclient import TestClient
import os
import secrets
import unittest
from unittest.mock import patch

from werkzeug.security import generate_password_hash
from app.common import GUEST_COOKIE, guest_digest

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
        self.owner.execute("INSERT INTO payment_cards(label,bank,recipient,number) VALUES('Тест','Банк','Магазин','0000000000000000')")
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
        self.assertEqual(200, self.admin.get("/shop").status_code)
        self.assertEqual(200, self.admin.get(f"/products/{pid}").status_code)
        self.assertEqual(403, self.submit(self.admin, "/shop", "/cart/add", product_id=pid).status_code)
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

    def test_guest_purchase_is_private_and_registration_keeps_history(self):
        _, pid, _ = self.create_product()
        self.assertEqual(302, self.import_csv(pid, "code\nGUEST-100\nGUEST-200\nGUEST-300\n").status_code)
        self.assertEqual("/shop", self.buyer.get("/").headers["location"])
        self.assertIn("Покупайте без регистрации", self.buyer.get("/shop").text)
        self.assertEqual(200, self.buyer.get("/orders").status_code)
        self.assertEqual(0, value(self.owner, "SELECT count(*) FROM customers WHERE guest_key_hash IS NOT NULL"))

        placed = self.submit(self.buyer, "/shop", "/orders/new", **{f"qty_{pid}": "2"})
        self.assertEqual(302, placed.status_code)
        detail = placed.headers["location"]
        oid = int(detail.rsplit("/", 1)[1])
        cookie = placed.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie)
        import re
        lifetime = int(re.search(r"max-age=(\d+)", cookie).group(1))
        # Три календарных месяца включают 89–92 дня, в зависимости от даты.
        self.assertGreater(lifetime, 88 * 24 * 3600)
        self.assertLess(lifetime, 93 * 24 * 3600)
        token = self.buyer.cookies.get(GUEST_COOKIE)
        guest = self.owner.execute("SELECT * FROM customers WHERE guest_key_hash=%s", (guest_digest(token),)).fetchone()
        self.assertIsNone(guest["email"])
        self.assertIsNone(guest["password_hash"])
        self.assertNotEqual(token, guest["guest_key_hash"])
        self.assertEqual(guest["id"], value(self.owner, "SELECT customer_id FROM orders WHERE id=%s", (oid,)))
        self.assertNotIn("GUEST-100", self.buyer.get(detail).text)
        self.assertEqual(404, self.another.get(detail).status_code)
        self.assertEqual(404, self.submit(self.another, "/shop", detail + "/cancel").status_code)
        self.another.cookies.set(GUEST_COOKIE, secrets.token_urlsafe(32))
        self.assertEqual(404, self.another.get(detail).status_code)
        self.assertEqual("/login", self.buyer.get("/admin").headers["location"])

        admin_detail = "/admin" + detail
        self.assertEqual(302, self.submit(self.admin, admin_detail, admin_detail + "/confirm", amount="1800").status_code)
        received = self.buyer.get(detail)
        self.assertIn("GUEST-100", received.text)
        self.assertIn("GUEST-200", received.text)
        self.assertNotIn("GUEST-100", self.admin.get(admin_detail).text)
        self.assertEqual(404, self.another.get(detail).status_code)

        # Регистрация сохраняет id гостя и закрепляет его покупки за аккаунтом.
        self.register_buyer(self.buyer, "guest-then-account@test.ru")
        self.assertIn("GUEST-100", self.buyer.get(detail).text)
        own = self.submit(self.buyer, "/shop", "/orders/new", **{f"qty_{pid}": "1"})
        own_detail = own.headers["location"]
        own_id = int(own_detail.rsplit("/", 1)[1])
        self.assertEqual(guest["id"], value(self.owner, "SELECT customer_id FROM orders WHERE id=%s", (own_id,)))
        self.assertIsNone(self.buyer.cookies.get(GUEST_COOKIE))
        self.assertEqual(302, self.submit(self.buyer, "/orders", "/logout").status_code)
        self.assertEqual(404, self.buyer.get(detail).status_code)
        self.assertEqual(404, self.buyer.get(own_detail).status_code)
    def test_guest_creation_rolls_back_on_shortage_and_reuses_identity(self):
        _, pid, _ = self.create_product()
        denied = self.submit(self.buyer, "/shop", "/orders/new", **{f"qty_{pid}": "1"})
        self.assertEqual(409, denied.status_code)
        self.assertIsNone(self.buyer.cookies.get(GUEST_COOKIE))
        self.assertEqual(0, value(self.owner, "SELECT count(*) FROM customers WHERE guest_key_hash IS NOT NULL"))
        self.assertEqual(302, self.import_csv(pid, "code\nGUEST-ONLY\n").status_code)
        first = self.submit(self.buyer, "/shop", "/orders/new", **{f"qty_{pid}": "1"})
        first_detail = first.headers["location"]
        token = self.buyer.cookies.get(GUEST_COOKIE)
        self.assertEqual(400, self.buyer.post(first_detail + "/cancel").status_code)
        self.assertEqual(302, self.submit(self.buyer, first_detail, first_detail + "/cancel").status_code)
        second = self.submit(self.buyer, "/shop", "/orders/new", **{f"qty_{pid}": "1"})
        self.assertEqual(302, second.status_code)
        self.assertEqual(token, self.buyer.cookies.get(GUEST_COOKIE))
        self.assertEqual(1, value(self.owner, "SELECT count(*) FROM customers WHERE guest_key_hash IS NOT NULL"))
        self.assertEqual(1, value(self.owner, "SELECT count(DISTINCT customer_id) FROM orders"))

    def test_async_cart_keeps_stock_checks_and_form_fallback(self):
        _, pid, _ = self.create_product()
        self.import_csv(pid, "code\nASYNC-ONE\nASYNC-TWO\n")
        self.buyer.headers["accept"] = "application/json"
        added = self.submit(self.buyer, "/shop", "/cart/add", product_id=pid)
        self.assertEqual(200, added.status_code)
        self.assertEqual(1, added.json()["cart_count"])
        self.assertNotIn("location", added.headers)
        self.assertEqual(1, self.buyer.get("/cart").context["cart_count"])
        shortage = self.submit(self.buyer, "/shop", "/cart/add", product_id=pid, quantity="2")
        self.assertEqual(409, shortage.status_code)
        self.assertIn("недостаточно", shortage.json()["message"])
        self.assertEqual(1, self.buyer.get("/cart").context["cart_count"])
        self.buyer.headers.pop("accept")
        normal = self.submit(self.buyer, "/shop", "/cart/add", product_id=pid)
        self.assertEqual((302, "/shop"), (normal.status_code, normal.headers["location"]))
        self.assertEqual(2, self.buyer.get("/cart").context["cart_count"])

    def test_async_cart_rejects_bad_csrf_role_and_quantity_limit(self):
        _, pid, _ = self.create_product()
        self.import_csv(pid, "code\n" + "\n".join(f"ASYNC-{n:03}" for n in range(25)) + "\n")
        self.buyer.headers["accept"] = "application/json"
        self.buyer.get("/shop")
        missing_token = self.buyer.post("/cart/add", data={"product_id": pid})
        self.assertEqual(400, missing_token.status_code)
        self.assertIn("устарела", missing_token.json()["message"])
        self.assertEqual(0, self.buyer.get("/cart").context["cart_count"])
        added = self.submit(self.buyer, "/shop", "/cart/add", product_id=pid, quantity="20")
        self.assertEqual(20, added.json()["cart_count"])
        limit = self.submit(self.buyer, "/shop", "/cart/add", product_id=pid)
        self.assertEqual(400, limit.status_code)
        self.assertIn("20", limit.json()["message"])
        self.assertEqual(20, self.buyer.get("/cart").context["cart_count"])
        self.admin.headers["accept"] = "application/json"
        forbidden = self.submit(self.admin, "/shop", "/cart/add", product_id=pid)
        self.assertEqual(403, forbidden.status_code)
        self.assertIn("прав", forbidden.json()["message"])

    def test_cart_uses_database_price_and_product_image_upload(self):
        import base64
        _, pid, _ = self.create_product()
        self.import_csv(pid, "code\nCART-ONE\nCART-TWO\n")
        image = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
        route = f"/admin/catalog/products/{pid}/image"
        self.assertEqual(302, self.submit(self.admin, "/admin/catalog", route, file=("cover.png", image, "image/png")).status_code)
        received = self.buyer.get(f"/product-images/{pid}")
        self.assertEqual("image/png", received.headers["content-type"])
        self.assertEqual(image, received.content)
        self.assertEqual(400, self.submit(self.admin, "/admin/catalog", route, file=("bad.svg", b"<svg></svg>", "image/svg+xml")).status_code)
        self.assertEqual(302, self.submit(self.buyer, "/shop", route, file=("cover.png", image, "image/png")).status_code)
        self.assertEqual(302, self.submit(self.buyer, "/shop", "/cart/add", product_id=pid, quantity="2", price="0.01").status_code)
        self.assertIn("1 800", self.buyer.get("/cart").text)
        placed = self.submit(self.buyer, "/cart", "/orders/new", method="card")
        self.assertEqual(302, placed.status_code)
        oid = int(placed.headers["location"].rsplit("/", 1)[1])
        self.assertEqual(1800, value(self.owner, "SELECT total FROM v_orders WHERE id=%s", (oid,)))
        self.assertEqual(0, self.buyer.get("/cart").context["cart_count"])
        self.assertEqual(302, self.submit(self.buyer, placed.headers["location"], placed.headers["location"]+"/submitted").status_code)
        self.assertIn("Проверяем перевод", self.buyer.get(placed.headers["location"]).text)
        self.assertEqual(409, self.submit(self.buyer, "/shop", placed.headers["location"]+"/cancel").status_code)
        self.assertNotIn("CART-ONE", self.buyer.get(placed.headers["location"]).text)

    def test_wallet_topup_and_payment_through_http_with_private_access(self):
        _, pid, _ = self.create_product()
        self.import_csv(pid, "code\nHTTP-WALLET\n")
        self.register_buyer(self.buyer, "wallet@test.ru")
        self.register_buyer(self.another, "wallet-other@test.ru")
        response = self.submit(self.buyer, "/balance", "/topups", amount="900")
        self.assertEqual(302, response.status_code)
        url = response.headers["location"]
        self.assertEqual(404, self.another.get(url).status_code)
        self.assertEqual(404, self.submit(self.another, "/balance", url+"/submitted").status_code)
        self.assertEqual(302, self.submit(self.buyer, url, url+"/submitted").status_code)
        self.assertEqual(403, self.buyer.get("/admin/cards").status_code)
        self.assertEqual(403, self.submit(self.buyer, "/balance", "/admin"+url+"/confirm", amount="900").status_code)
        self.assertEqual(409, self.submit(self.admin, "/admin"+url, "/admin"+url+"/confirm", amount="899").status_code)
        self.assertEqual(302, self.submit(self.admin, "/admin"+url, "/admin"+url+"/confirm", amount="900").status_code)
        self.assertEqual(900, self.buyer.get("/balance").context["balance"])
        self.submit(self.buyer, "/shop", "/cart/add", product_id=pid)
        placed = self.submit(self.buyer, "/cart", "/orders/new", method="wallet")
        self.assertEqual(302, placed.status_code)
        self.assertEqual(0, self.buyer.get("/balance").context["balance"])
        self.assertIn("HTTP-WALLET", self.buyer.get(placed.headers["location"]).text)
        self.assertEqual(404, self.another.get(placed.headers["location"]).status_code)

    def test_expired_guest_cookie_is_rejected_by_server(self):
        _, pid, _ = self.create_product()
        self.import_csv(pid, "code\nEXPIRED-GUEST\n")
        placed = self.submit(self.buyer, "/shop", "/orders/new", **{f"qty_{pid}": "1"})
        url = placed.headers["location"]
        self.assertEqual(200, self.buyer.get(url).status_code)
        self.owner.execute("UPDATE customers SET guest_expires_at=now()-interval '1 second' WHERE guest_key_hash IS NOT NULL")
        self.assertEqual(404, self.buyer.get(url).status_code)

    def test_missing_requisites_rolls_back_order_and_keeps_cart(self):
        _, pid, _ = self.create_product()
        self.import_csv(pid, "code\nNO-CARD\n")
        self.submit(self.buyer, "/shop", "/cart/add", product_id=pid)
        self.owner.execute("UPDATE payment_cards SET active=false")
        self.assertEqual(409, self.submit(self.buyer, "/cart", "/orders/new", method="card").status_code)
        self.assertEqual(0, value(self.owner, "SELECT count(*) FROM orders"))
        self.assertEqual(0, value(self.owner, "SELECT count(*) FROM customers WHERE guest_key_hash IS NOT NULL"))
        self.assertEqual(1, self.buyer.get("/cart").context["cart_count"])
