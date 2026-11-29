import logging
import os
import re
from datetime import date, datetime
from decimal import Decimal

import psycopg
from fastapi import FastAPI, Depends, Request
from fastapi.responses import HTMLResponse
from starlette.exceptions import HTTPException
from starlette.middleware.sessions import SessionMiddleware
from starlette.staticfiles import StaticFiles
from werkzeug.security import check_password_hash, generate_password_hash

from app import catalog, orders, reports
from app.common import (
    form_contract,
    abort,
    access,
    check_form,
    label,
    one,
    page,
    redirect,
    rows,
    templates,
    transaction,
)
from app.db import ROOT, query_file

app = FastAPI(
    title="Тираж",
    default_response_class=HTMLResponse,
    dependencies=[Depends(check_form, scope="function"), Depends(transaction, scope="function")],
)
app.add_middleware(
    SessionMiddleware, secret_key=os.environ["SESSION_SECRET"], same_site="lax", max_age=None
)
app.mount("/static", StaticFiles(directory=ROOT / "app/static"), name="static")
for router in (catalog.router, orders.router, reports.router):
    app.include_router(router)


@app.middleware("http")
async def response_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    if not request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def display(value):
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")
    if isinstance(value, Decimal):
        return f"{value:,.2f}".replace(",", " ").replace(".", ",").removesuffix(",00")
    return value


templates.env.filters["display"] = display


@app.exception_handler(psycopg.Error)
def database_error(request: Request, exc):
    messages = {
        "23505": "Значение уже используется. Изменения отменены.",
        "23503": "Запись связана с другими данными. Операция отменена.",
        "23514": "Значение нарушает ограничение базы данных.",
        "22003": "Число выходит за допустимый диапазон.",
        "40P01": "Конфликт транзакций. Повторите операцию.",
    }
    msg = exc.diag.message_primary if exc.sqlstate == "P0001" else messages.get(exc.sqlstate)
    if not msg:
        logging.exception("Ошибка PostgreSQL")
    return page(
        request,
        "error.html",
        "",
        status_code=409 if msg else 503,
        message=msg or "База данных временно недоступна.",
    )


@app.exception_handler(HTTPException)
def http_error(request: Request, exc):
    if exc.status_code == 302:
        return redirect(exc.headers["Location"])
    fallback = {
        403: "Недостаточно прав для этого действия.",
        404: "Запись или страница не найдена.",
        413: "Файл слишком большой. Максимум 256 КиБ.",
    }
    return page(
        request,
        "error.html",
        "",
        status_code=exc.status_code,
        message=fallback.get(exc.status_code, exc.detail),
    )


@app.get("/")
def home(request: Request):
    return redirect(
        "/login"
        if not request.state.user
        else ("/admin" if request.state.user["role"] == "admin" else "/shop")
    )


@app.get("/login")
@app.post(
    "/login",
    status_code=302,
    openapi_extra=form_contract("email", "password", required=("email", "password")),
)
def login(request: Request):
    if request.method == "GET":
        return page(request, "login.html", "", register=False)
    account = one(
        request,
        "SELECT * FROM customers WHERE email=%s",
        (request.state.form.get("email", "").strip().lower(),),
    )
    if not account or not check_password_hash(
        account["password_hash"], request.state.form.get("password", "")
    ):
        return page(
            request,
            "login.html",
            "",
            register=False,
            problem="Проверьте почту и пароль.",
            status_code=401,
        )
    request.session.clear()
    request.session["uid"] = account["id"]
    return redirect("/")


@app.get("/register")
@app.post(
    "/register",
    status_code=302,
    openapi_extra=form_contract(
        "name", "email", "password", required=("name", "email", "password")
    ),
)
def register(request: Request):
    if request.method == "GET":
        return page(request, "login.html", "", register=True)
    password = request.state.form.get("password", "")
    email = label(request.state.form.get("email"), 150).lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or not 8 <= len(password) <= 128:
        abort(400, "Введите корректную почту и пароль длиной от 8 до 128 знаков.")
    buyer = one(
        request,
        "SELECT register_buyer(%s,%s,%s) AS id",
        (label(request.state.form.get("name"), 90), email, generate_password_hash(password)),
    )
    request.session.clear()
    request.session["uid"] = buyer["id"]
    return redirect("/shop")


@app.post("/logout", status_code=302, openapi_extra=form_contract())
def logout(request: Request):
    request.session.clear()
    return redirect("/login")


@app.get("/admin", dependencies=[Depends(access("admin"))])
def dashboard(request: Request):
    days = rows(request, query_file("dynamics"))
    # Метрики и график периода используют один снимок агрегата.
    inventory_mix = one(
        request,
        "SELECT coalesce(sum(available),0) AS available, coalesce(sum(reserved),0) AS reserved, coalesce(sum(sold),0) AS sold FROM v_stock",
    )
    metrics = {
        "revenue": sum(r["revenue"] for r in days),
        "paid": sum(r["paid"] for r in days),
        "pending": one(request, "SELECT count(*) AS n FROM orders WHERE status='pending'")["n"],
        "available": inventory_mix["available"],
    }
    recent = rows(request, "SELECT * FROM v_orders ORDER BY created_at DESC,id DESC LIMIT 6")
    for r in recent:
        r["created_label"] = r["created_at"].strftime("%d.%m · %H:%M")
    stock = rows(
        request,
        "SELECT name||' · '||trunc(nominal)::text||' ₽' AS name,available FROM v_stock WHERE active ORDER BY available,id LIMIT 4",
    )
    today = one(request, "SELECT current_date AS d")["d"]
    months = (
        "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
    )
    return page(
        request,
        "dashboard.html",
        "dashboard",
        metrics=metrics,
        inventory_mix=inventory_mix,
        recent=recent,
        stock=stock,
        today_label=f"{today.day} {months[today.month-1]} {today.year}",
        days=[dict(label=r["day"].strftime("%d.%m"), value=r["revenue"]) for r in days],
    )
