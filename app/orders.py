from fastapi import APIRouter, Depends, Request
import secrets
from datetime import timezone
from app.common import form_contract, abort, flash, redirect
from app.common import access, amount, integer, one, order_or_404, page, paginate, rows
from app.common import GUEST_COOKIE, customer_ids, guest_digest
from app.db import query_file

router = APIRouter()


@router.post(
    "/orders/new",
    dependencies=[Depends(access("buyer", allow_guest=True))],
    status_code=302,
    openapi_extra=form_contract("method", quantities=True),
)
def new(request: Request):
    requested = []
    for key, value in request.state.form.items():
        if key.startswith("qty_"):
            pid = integer(key[4:])
            qty = integer(value or 0, 0, 20)
            requested.extend([pid] * qty)
    if not any(key.startswith("qty_") for key in request.state.form):
        for pid, qty in request.session.get("cart", {}).items():
            requested.extend([int(pid)] * qty)
    if not 1 <= len(requested) <= 20:
        abort(400, "Добавьте в заказ от 1 до 20 сертификатов.")
    method = request.state.form.get("method", "card")
    if method not in ("card", "wallet"):
        abort(400, "Выберите способ оплаты.")
    if method == "wallet" and not request.state.user:
        abort(403, "Для оплаты с баланса войдите в аккаунт.")
    customer = request.state.user or request.state.guest
    guest_token = request.cookies.get(GUEST_COOKIE) if not request.state.user else None
    if not customer:
        guest_token = secrets.token_urlsafe(32)
        customer = one(
            request,
            "SELECT create_guest_buyer(%s) AS id",
            (guest_digest(guest_token),),
        )
    if not request.state.user:
        request.state.conn.execute(
            "SELECT set_config('store.actor',%s,true)", (f"guest:{customer['id']}",)
        )
    oid = one(
        request, "SELECT place_order(%s,%s::bigint[]) AS oid", (customer["id"], requested)
    )["oid"]
    if method == "wallet":
        request.state.conn.execute("SELECT pay_from_wallet(%s,%s)", (oid, customer["id"]))
        flash(request, "Заказ оплачен с баланса. Коды уже в покупках.")
    else:
        request.state.conn.execute("SELECT prepare_transfer(%s)", (oid,))
        flash(request, "Коды зарезервированы. Реквизиты для оплаты — ниже.")
    request.session.pop("cart", None)
    response = redirect(f"/orders/{oid}")
    if guest_token:
        expiry = one(request, "SELECT guest_expires_at FROM customers WHERE id=%s", (customer["id"],))["guest_expires_at"]
        remaining = one(request, "SELECT extract(epoch FROM %s::timestamptz-clock_timestamp())::integer AS seconds", (expiry,))["seconds"]
        response.set_cookie(
            GUEST_COOKIE,
            guest_token,
            max_age=remaining,
            expires=expiry.astimezone(timezone.utc),
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
        )
    return response


@router.get("/admin/orders", dependencies=[Depends(access("admin"))])
@router.get("/orders", dependencies=[Depends(access("buyer", allow_guest=True))])
def collection(request: Request):
    admin = bool(request.state.user and request.state.user["role"] == "admin")
    if request.url.path.startswith("/admin/") != admin:
        abort(403)
    status = request.query_params.get("status", "")
    q = request.query_params.get("q", "").strip()[:80]
    sort = request.query_params.get("sort", "recent")
    filters = ["TRUE"]
    params = []
    if not admin:
        filters.append("customer_id=ANY(%s::bigint[])")
        params.append(customer_ids(request))
    if status:
        filters.append("status=%s")
        params.append(status)
    if q:
        filters.append("(customer ILIKE %s OR id::text=%s)")
        params.extend(["%" + q + "%", q.lstrip("#")])
    ordering = {
        "recent": "created_at DESC,id DESC",
        "old": "created_at,id",
        "total": "total DESC,id DESC",
    }.get(sort, "created_at DESC,id DESC")
    records, pager = paginate(
        request,
        "SELECT * FROM v_orders WHERE " + " AND ".join(filters) + " ORDER BY " + ordering,
        params,
    )
    return page(
        request,
        "orders.html",
        "orders" if admin else "my-orders",
        records=records,
        pager=pager,
        status=status,
        sort=sort,
        q=q,
    )


@router.get("/admin/orders/{oid:int}", dependencies=[Depends(access("admin"))])
@router.get("/orders/{oid:int}", dependencies=[Depends(access("buyer", allow_guest=True))])
def detail(request: Request, oid: int):
    admin = bool(request.state.user and request.state.user["role"] == "admin")
    if request.url.path.startswith("/admin/") != admin:
        abort(403)
    order = order_or_404(request, oid)
    items = rows(
        request,
        """SELECT i.id,s.name,p.title,p.region,p.currency,p.nominal,i.unit_price FROM items i JOIN products p ON p.id=i.product_id
                  JOIN services s ON s.id=p.service_id WHERE i.order_id=%s ORDER BY i.id""",
        (oid,),
    )
    codes = (
        {}
        if admin
        else {
            r["item_id"]: r["token"]
            for r in rows(
                request, "SELECT * FROM buyer_codes(%s,%s)", (oid, order["customer_id"])
            )
        }
    )
    history = (
        rows(request, query_file("customer_history"), {"customer_id": order["customer_id"]})
        if admin
        else []
    )
    return page(
        request,
        "detail.html",
        "orders" if admin else "my-orders",
        order=order,
        items=items,
        codes=codes,
        history=history,
        payment=one(request, "SELECT amount,paid_at FROM payments WHERE order_id=%s", (oid,)),
        card=one(request, "SELECT * FROM payment_cards WHERE id=%s", (order["card_id"],)) if order["card_id"] else None,
    )


@router.post(
    "/orders/{oid:int}/cancel",
    dependencies=[Depends(access(allow_guest=True))],
    status_code=302,
    openapi_extra=form_contract(),
)
def cancel(request: Request, oid: int):
    order_or_404(request, oid)
    request.state.conn.execute("SELECT close_order(%s,'cancelled')", (oid,))
    flash(request, "Заказ отменён. Коды освобождены.")
    admin = request.state.user and request.state.user["role"] == "admin"
    return redirect(("/admin" if admin else "") + f"/orders/{oid}")


@router.post(
    "/admin/orders/{oid:int}/confirm",
    dependencies=[Depends(access("admin"))],
    status_code=302,
    openapi_extra=form_contract("amount", required=("amount",)),
)
def confirm(request: Request, oid: int):
    request.state.conn.execute(
        "SELECT confirm_order(%s,%s)", (oid, amount(request.state.form.get("amount")))
    )
    flash(request, "Оплата подтверждена. Коды доступны покупателю.")
    return redirect(f"/admin/orders/{oid}")


@router.post("/orders/{oid:int}/submitted", dependencies=[Depends(access("buyer", allow_guest=True))],
             status_code=302, openapi_extra=form_contract())
def submitted(request: Request, oid: int):
    order_or_404(request, oid)
    request.state.conn.execute("SELECT submit_order_payment(%s)", (oid,))
    flash(request, "Перевод отправлен на проверку. После подтверждения здесь появятся коды.")
    return redirect(f"/orders/{oid}")


@router.post("/orders/{oid:int}/wallet", dependencies=[Depends(access("buyer"))],
             status_code=302, openapi_extra=form_contract())
def wallet_payment(request: Request, oid: int):
    order_or_404(request, oid)
    request.state.conn.execute("SELECT pay_from_wallet(%s,%s)", (oid, request.state.user["id"]))
    flash(request, "Заказ оплачен с баланса. Сертификаты выданы.")
    return redirect(f"/orders/{oid}")


@router.post("/admin/orders/{oid:int}/reject", dependencies=[Depends(access("admin"))],
             status_code=302, openapi_extra=form_contract())
def reject_payment(request: Request, oid: int):
    request.state.conn.execute("SELECT reject_order_payment(%s)", (oid,))
    flash(request, "Оплата отклонена, заказ отменён. Коды освобождены.")
    return redirect(f"/admin/orders/{oid}")


@router.get("/admin/audit", dependencies=[Depends(access("admin"))])
def audit(request: Request):
    oid = request.query_params.get("order", "")
    if oid:
        records = rows(request, query_file("order_audit"), {"order_id": integer(oid)})
        pager = None
    else:
        records, pager = paginate(request, "SELECT * FROM audit_log ORDER BY id DESC", [])
    return page(request, "audit.html", "audit", records=records, pager=pager, oid=oid)
