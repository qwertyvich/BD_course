import hmac
import os
import re
from datetime import date, datetime
from decimal import Decimal

import psycopg
from flask import Flask, abort, flash, g, get_flashed_messages, redirect, request, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from app import catalog, orders, reports
from app.common import access, csrf, label, one, page, rows
from app.db import query_file

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ["SESSION_SECRET"],
    MAX_CONTENT_LENGTH=256 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)
for routes in (catalog.bp, orders.bp, reports.bp):
    app.register_blueprint(routes)


@app.before_request
def identify():
    g.user = None
    if request.endpoint == "static":
        return
    if "uid" in session:
        g.user = one("SELECT id,name,email,role FROM customers WHERE id=%s", (session["uid"],))
    expected = session.get("csrf")
    if request.method == "POST" and (
        not expected
        or not hmac.compare_digest(request.form.get("csrf_token", "").encode(), expected.encode())
    ):
        abort(400, "Форма устарела. Откройте страницу ещё раз.")


@app.after_request
def finish(response):
    if "conn" in g:
        if response.status_code < 400:
            g.conn.commit()
        else:
            g.conn.rollback()
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.teardown_request
def disconnect(_error):
    if "conn" in g:
        g.conn.close()


@app.context_processor
def context():
    return {"user": g.get("user"), "csrf_token": csrf(), "flashes": get_flashed_messages()}


@app.template_filter("display")
def display(value):
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")
    if isinstance(value, Decimal):
        return f"{value:,.2f}".replace(",", " ").replace(".", ",").removesuffix(",00")
    return value


@app.errorhandler(psycopg.Error)
def database_error(exc):
    if "conn" in g:
        g.conn.rollback()
    messages = {
        "23505": "Значение уже используется. Изменения отменены.",
        "23503": "Запись связана с другими данными. Операция отменена.",
        "23514": "Значение нарушает ограничение базы данных.",
        "22003": "Число выходит за допустимый диапазон.",
        "40P01": "Конфликт транзакций. Повторите операцию.",
    }
    msg = exc.diag.message_primary if exc.sqlstate == "P0001" else messages.get(exc.sqlstate)
    if not msg:
        app.logger.exception("Ошибка PostgreSQL")
    return page("error.html", "", message=msg or "База данных временно недоступна."), (
        409 if msg else 503
    )


@app.errorhandler(HTTPException)
def http_error(exc):
    fallback = {
        403: "Недостаточно прав для этого действия.",
        404: "Запись или страница не найдена.",
        413: "Файл слишком большой. Максимум 256 КиБ.",
    }
    return page("error.html", "", message=fallback.get(exc.code, exc.description)), exc.code


@app.get("/")
def home():
    return redirect(
        "/login" if not g.user else ("/admin" if g.user["role"] == "admin" else "/shop")
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return page("login.html", "", register=False)
    account = one(
        "SELECT * FROM customers WHERE email=%s", (request.form.get("email", "").strip().lower(),)
    )
    if not account or not check_password_hash(
        account["password_hash"], request.form.get("password", "")
    ):
        return page("login.html", "", register=False, problem="Проверьте почту и пароль."), 401
    session.clear()
    session["uid"] = account["id"]
    return redirect("/")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return page("login.html", "", register=True)
    password = request.form.get("password", "")
    email = label(request.form.get("email"), 150).lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or not 8 <= len(password) <= 128:
        abort(400, "Введите корректную почту и пароль длиной от 8 до 128 знаков.")
    buyer = one(
        "SELECT register_buyer(%s,%s,%s) AS id",
        (label(request.form.get("name"), 90), email, generate_password_hash(password)),
    )
    session.clear()
    session["uid"] = buyer["id"]
    return redirect("/shop")


@app.post("/logout")
def logout():
    session.clear()
    return redirect("/login")


@app.get("/admin")
@access("admin")
def dashboard():
    days = rows(query_file("dynamics"))
    # Метрики и график периода используют один снимок агрегата.
    metrics = {
        "revenue": sum(r["revenue"] for r in days),
        "paid": sum(r["paid"] for r in days),
        "pending": one("SELECT count(*) AS n FROM orders WHERE status='pending'")["n"],
        "available": one("SELECT coalesce(sum(available),0) AS n FROM v_stock")["n"],
    }
    recent = rows("SELECT * FROM v_orders ORDER BY created_at DESC,id DESC LIMIT 6")
    for r in recent:
        r["created_label"] = r["created_at"].strftime("%d.%m · %H:%M")
    stock = rows(
        "SELECT name||' · '||trunc(nominal)::text||' ₽' AS name,available FROM v_stock WHERE active ORDER BY available,id LIMIT 4"
    )
    today = one("SELECT current_date AS d")["d"]
    months = (
        "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
    )
    return page(
        "dashboard.html",
        "dashboard",
        metrics=metrics,
        recent=recent,
        stock=stock,
        today_label=f"{today.day} {months[today.month-1]} {today.year}",
        days=[dict(label=r["day"].strftime("%d.%m"), value=r["revenue"]) for r in days],
    )
