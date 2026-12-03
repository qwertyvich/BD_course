from decimal import Decimal, InvalidOperation
import secrets
import hmac
import hashlib

from fastapi import Request, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.formparsers import FormParser, MultiPartParser, MultiPartException
from app.db import ROOT, connect

templates = Jinja2Templates(directory=ROOT / "app/templates")
MAX_BODY = 3 * 1024 * 1024
GUEST_COOKIE = "fikus_guest"


def guest_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def abort(status, message=None):
    raise HTTPException(status, detail=message)


def redirect(url):
    return RedirectResponse(url, status_code=302)


async def check_form(request: Request):
    """Принять ограниченную по размеру форму и проверить CSRF перед изменением данных."""
    if request.method != "POST":
        yield
        return

    async def limited_stream():
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_BODY:
                abort(413)
            yield chunk

    content_length = request.headers.get("content-length", "")
    if content_length.isdigit() and int(content_length) > MAX_BODY:
        abort(413)
    media = request.headers.get("content-type", "").split(";")[0].lower()
    if media == "multipart/form-data":
        parser = MultiPartParser(request.headers, limited_stream(), max_files=1, max_fields=100)
    elif media == "application/x-www-form-urlencoded":
        parser = FormParser(request.headers, limited_stream())
    else:
        abort(400, "Ожидается HTML-форма.")
    try:
        form = await parser.parse()
    except MultiPartException:
        abort(400, "Некорректная форма загрузки.")
    try:
        if any(not isinstance(value, str) and key != "file" for key, value in form.multi_items()):
            abort(400, "Файл можно приложить только в поле загрузки.")
        token = form.get("csrf_token")
        expected = request.session.get("csrf")
        if (
            not isinstance(token, str)
            or not expected
            or not hmac.compare_digest(token.encode(), expected.encode())
        ):
            abort(400, "Форма устарела. Откройте страницу ещё раз.")
        request.state.form = form
        yield
    finally:
        await form.close()


def transaction(request: Request):
    # Контекст psycopg фиксирует изменения при успехе и откатывает при исключении.
    with connect() as conn:
        request.state.conn = conn
        conn.execute("SET LOCAL lock_timeout = '5s'")
        uid = request.session.get("uid")
        request.state.user = (
            one(request, "SELECT id,name,email,role FROM customers WHERE id=%s", (uid,))
            if uid
            else None
        )
        guest_token = request.cookies.get(GUEST_COOKIE, "")
        request.state.guest = (
            one(
                request,
                "SELECT id,name,role,guest_expires_at FROM customers WHERE guest_key_hash=%s AND guest_expires_at>clock_timestamp()",
                (guest_digest(guest_token),),
            )
            if len(guest_token) == 43
            else None
        )
        actor = str(uid) if request.state.user else (
            f"guest:{request.state.guest['id']}" if request.state.guest else "guest"
        )
        conn.execute("SELECT set_config('store.actor',%s,true)", (actor,))
        yield


def one(request, statement, args=None):
    return request.state.conn.execute(statement, args).fetchone()


def rows(request, statement, args=None):
    return request.state.conn.execute(statement, args).fetchall()


def access(role=None, allow_guest=False):
    def check(request: Request):
        user = request.state.user
        if not user:
            if allow_guest:
                return
            raise HTTPException(302, headers={"Location": "/login"})
        if role and user["role"] != role:
            abort(403)

    return check


def flash(request, message):
    request.session.setdefault("messages", []).append(message)


def page(request, template, active, status_code=200, **values):
    if "csrf" not in request.session:
        request.session["csrf"] = secrets.token_urlsafe(32)
    return templates.TemplateResponse(
        request=request,
        name=template,
        status_code=status_code,
        context={
            "active": active,
            "user": getattr(request.state, "user", None),
            "guest_customer": getattr(request.state, "guest", None),
            "admin": bool(getattr(request.state, "user", None) and request.state.user["role"] == "admin"),
            "cart_count": sum(request.session.get("cart", {}).values()),
            "csrf_token": request.session["csrf"],
            "flashes": request.session.pop("messages", []),
            **values,
        },
    )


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


def paginate(request, statement, params, per_page=15):
    # Вызывающий код передаёт SQL с устойчивым ORDER BY. Пользовательские значения — параметры.
    page_no = integer(request.query_params.get("page", 1), 1, 1000000)
    records = rows(
        request,
        statement + " LIMIT %s OFFSET %s",
        (*params, per_page + 1, (page_no - 1) * per_page),
    )
    return records[:per_page], {"number": page_no, "next": len(records) > per_page}


def customer_ids(request):
    """Заказы аккаунта и гостя из этого браузера доступны независимо от входа."""
    user = request.state.user
    guest = request.state.guest
    return [c["id"] for c in (user, guest) if c and c["role"] == "buyer"]


def order_or_404(request, oid):
    order = one(request, "SELECT * FROM v_orders WHERE id=%s", (oid,))
    admin = request.state.user and request.state.user["role"] == "admin"
    if not order or (
        not admin and order["customer_id"] not in customer_ids(request)
    ):
        abort(404)
    return order


def form_contract(*fields, required=(), upload=False, quantities=False):
    """Документация форм, обрабатываемых check_form."""
    properties = {"csrf_token": {"type": "string", "description": "Токен из формы текущей сессии"}}
    properties.update({name: {"type": "string"} for name in fields})
    schema = {"type": "object", "properties": properties, "required": ["csrf_token", *required]}
    if upload:
        properties["file"] = {"type": "string", "format": "binary"}
    if quantities:
        schema["additionalProperties"] = {"type": "integer", "minimum": 0, "maximum": 20}
        schema["example"] = {"csrf_token": "…", "qty_1": 2}
    media = "multipart/form-data" if upload else "application/x-www-form-urlencoded"
    return {"requestBody": {"required": True, "content": {media: {"schema": schema}}}}
