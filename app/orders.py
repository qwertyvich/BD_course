from fastapi import APIRouter, Depends, Request
from app.common import form_contract, abort, flash, redirect
from app.common import access, amount, integer, one, order_or_404, page, paginate, rows
from app.db import query_file

router = APIRouter()


@router.post(
    "/orders/new",
    dependencies=[Depends(access("buyer"))],
    status_code=302,
    openapi_extra=form_contract(quantities=True),
)
def new(request: Request):
    requested = []
    for key, value in request.state.form.items():
        if key.startswith("qty_"):
            pid = integer(key[4:])
            qty = integer(value or 0, 0, 20)
            requested.extend([pid] * qty)
    oid = one(
        request, "SELECT place_order(%s,%s::bigint[]) AS oid", (request.state.user["id"], requested)
    )["oid"]
    flash(request, "Коды зарезервированы на 30 минут.")
    return redirect(f"/orders/{oid}")


@router.get("/admin/orders", dependencies=[Depends(access())])
@router.get("/orders", dependencies=[Depends(access())])
def collection(request: Request):
    admin = request.state.user["role"] == "admin"
    if request.url.path.startswith("/admin/") != admin:
        abort(403)
    status = request.query_params.get("status", "")
    q = request.query_params.get("q", "").strip()[:80]
    sort = request.query_params.get("sort", "recent")
    filters = ["TRUE"]
    params = []
    if not admin:
        filters.append("customer_id=%s")
        params.append(request.state.user["id"])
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


@router.get("/admin/orders/{oid:int}", dependencies=[Depends(access())])
@router.get("/orders/{oid:int}", dependencies=[Depends(access())])
def detail(request: Request, oid: int):
    admin = request.state.user["role"] == "admin"
    if request.url.path.startswith("/admin/") != admin:
        abort(403)
    order = order_or_404(request, oid)
    items = rows(
        request,
        """SELECT i.id,s.name,p.nominal,i.unit_price FROM items i JOIN products p ON p.id=i.product_id
                  JOIN services s ON s.id=p.service_id WHERE i.order_id=%s ORDER BY i.id""",
        (oid,),
    )
    codes = (
        {}
        if admin
        else {
            r["item_id"]: r["token"]
            for r in rows(
                request, "SELECT * FROM buyer_codes(%s,%s)", (oid, request.state.user["id"])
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
    )


@router.post(
    "/orders/{oid:int}/cancel",
    dependencies=[Depends(access())],
    status_code=302,
    openapi_extra=form_contract(),
)
def cancel(request: Request, oid: int):
    order_or_404(request, oid)
    request.state.conn.execute("SELECT close_order(%s,'cancelled')", (oid,))
    flash(request, "Заказ отменён. Коды освобождены.")
    return redirect(("/admin" if request.state.user["role"] == "admin" else "") + f"/orders/{oid}")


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


@router.get("/admin/audit", dependencies=[Depends(access("admin"))])
def audit(request: Request):
    oid = request.query_params.get("order", "")
    if oid:
        records = rows(request, query_file("order_audit"), {"order_id": integer(oid)})
        pager = None
    else:
        records, pager = paginate(request, "SELECT * FROM audit_log ORDER BY id DESC", [])
    return page(request, "audit.html", "audit", records=records, pager=pager, oid=oid)
