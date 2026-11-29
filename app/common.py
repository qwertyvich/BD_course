from decimal import Decimal, InvalidOperation
from functools import wraps
import secrets
from flask import abort, g, redirect, render_template, request, session
from app.db import connect


def db():
    if "conn" not in g:
        g.conn = connect()
        g.conn.execute(
            "SELECT set_config('store.actor',%s,true)", (str(session.get("uid", "guest")),)
        )
    return g.conn


def rows(statement, args=None):
    return db().execute(statement, args).fetchall()


def one(statement, args=None):
    return db().execute(statement, args).fetchone()


def access(role=None):
    def decorate(fn):
        @wraps(fn)
        def checked(*args, **kwargs):
            if not g.user:
                return redirect("/login")
            if role and g.user["role"] != role:
                abort(403)
            return fn(*args, **kwargs)

        return checked

    return decorate


def csrf():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def page(template, active, **kw):
    return render_template(template, active=active, **kw)


def integer(value, low=1, high=2**63 - 1):
    try:
        number = int(value)
    except (TypeError, ValueError):
        abort(400, "Введите целое число.")
    if not low <= number <= high:
        abort(400, "Число за пределами допустимого диапазона.")
    return number


def amount(value):
    try:
        n = Decimal(value or "")
        if not n.is_finite() or not 0 < n < 10**11 or n != n.quantize(Decimal(".01")):
            raise ValueError
        return n
    except (InvalidOperation, ValueError):
        abort(400, "Введите положительную сумму с точностью до копейки.")


def label(value, limit):
    value = (value or "").strip()
    if not 1 <= len(value) <= limit:
        abort(400, f"Текст должен содержать от 1 до {limit} знаков.")
    return value


def paginate(statement, params, per_page=15):
    # Вызывающий код передаёт SQL с устойчивым ORDER BY. Пользовательские значения — параметры.
    page_no = integer(request.args.get("page", 1), 1, 1000000)
    records = rows(
        statement + " LIMIT %s OFFSET %s", (*params, per_page + 1, (page_no - 1) * per_page)
    )
    return records[:per_page], {"number": page_no, "next": len(records) > per_page}


def order_or_404(oid):
    order = one("SELECT * FROM v_orders WHERE id=%s", (oid,))
    if not order or (g.user["role"] != "admin" and order["customer_id"] != g.user["id"]):
        abort(404)
    return order
