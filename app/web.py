import logging
import os
import re
from datetime import date, datetime
from decimal import Decimal

import psycopg
from fastapi import FastAPI, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.exceptions import HTTPException
from starlette.middleware.sessions import SessionMiddleware
from starlette.staticfiles import StaticFiles
from werkzeug.security import check_password_hash, generate_password_hash

from app import cart, catalog, orders, reports, wallet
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
    GUEST_COOKIE,
    guest_digest,
)
from app.db import ROOT, query_file

app = FastAPI(
    title="CifMarket · цифровые подарочные сертификаты",
    default_response_class=HTMLResponse,
    dependencies=[Depends(check_form, scope="function"), Depends(transaction, scope="function")],
)
app.add_middleware(
    SessionMiddleware, secret_key=os.environ["SESSION_SECRET"], same_site="lax", max_age=None
)
app.mount("/static", StaticFiles(directory=ROOT / "app/static"), name="static")
for router in (cart.router, catalog.router, orders.router, reports.router, wallet.router):
    app.include_router(router)


@app.middleware("http")
async def response_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    if not request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def display(value):
    if value is None:
        return "—"
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")
    if isinstance(value, Decimal):
        return f"{value:,.2f}".replace(",", " ").replace(".", ",").removesuffix(",00")
    return value


templates.env.filters["display"] = display
templates.env.filters["card_number"] = lambda value: " ".join(value[i:i+4] for i in range(0, len(value), 4))


@app.exception_handler(psycopg.Error)
def database_error(request: Request, exc):
    messages = {
        "23505": "Значение уже используется. Изменения отменены.",
        "23503": "Запись связана с другими данными. Операция отменена.",
        "23514": "Значение нарушает ограничение базы данных.",
        "22003": "Число выходит за допустимый диапазон.",
        "40P01": "Конфликт транзакций. Повторите операцию.",
        "55P03": "Данные заняты другой операцией. Повторите действие через несколько секунд.",
    }
    msg = exc.diag.message_primary if exc.sqlstate == "P0001" else messages.get(exc.sqlstate)
    if not msg:
        logging.exception("Ошибка PostgreSQL")
    if "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"message": msg or "База данных временно недоступна."}, status_code=409 if msg else 503)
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
        413: "Файл слишком большой. Изображение — до 2 МиБ, форма — до 3 МиБ.",
    }
    if "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"message": fallback.get(exc.status_code, exc.detail)}, status_code=exc.status_code)
    return page(
        request,
        "error.html",
        "",
        status_code=exc.status_code,
        message=fallback.get(exc.status_code, exc.detail),
    )


@app.get("/")
def home(request: Request):
    user = request.state.user
    return redirect("/admin" if user and user["role"] == "admin" else "/shop")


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
    cart_value = request.session.get("cart", {})
    request.session.clear()
    request.session["uid"] = account["id"]
    request.session["cart"] = cart_value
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
    values = (label(request.state.form.get("name"), 90), email, generate_password_hash(password))
    if request.state.guest:
        buyer = one(request, "SELECT register_guest_buyer(%s,%s,%s,%s) AS id", (guest_digest(request.cookies[GUEST_COOKIE]), *values))
    else:
        buyer = one(request, "SELECT register_buyer(%s,%s,%s) AS id", values)
    cart_value = request.session.get("cart", {})
    request.session.clear()
    request.session["uid"] = buyer["id"]
    request.session["cart"] = cart_value
    response = redirect("/shop")
    response.delete_cookie(GUEST_COOKIE)
    return response


@app.post("/logout", status_code=302, openapi_extra=form_contract())
def logout(request: Request):
    cart_value = request.session.get("cart", {})
    request.session.clear()
    request.session["cart"] = cart_value
    return redirect("/shop")


@app.get("/admin", dependencies=[Depends(access("admin"))])
def dashboard(request: Request):
    inventory_mix = one(request, "SELECT coalesce(sum(available),0) AS available, coalesce(sum(reserved),0) AS reserved, coalesce(sum(sold),0) AS sold FROM v_stock")
    return page(request, "dashboard.html", "payments", inventory_mix=inventory_mix,
                recent=rows(request, "SELECT * FROM v_orders WHERE status='pending' ORDER BY (submitted_at IS NOT NULL) DESC,id DESC LIMIT 8"),
                topups=rows(request, "SELECT t.*,c.name AS customer FROM topups t JOIN customers c ON c.id=t.customer_id WHERE t.status IN ('pending','submitted') ORDER BY t.id DESC LIMIT 5"))
