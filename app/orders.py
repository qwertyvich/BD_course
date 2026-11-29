from flask import Blueprint, abort, flash, g, redirect, request
from app.common import access, amount, db, integer, one, order_or_404, page, paginate, rows
from app.db import query_file

bp = Blueprint("orders", __name__)


@bp.post("/orders/new")
@access("buyer")
def new():
    requested = []
    for key, value in request.form.items():
        if key.startswith("qty_"):
            pid = integer(key[4:])
            qty = integer(value or 0, 0, 20)
            requested.extend([pid] * qty)
    oid = one("SELECT place_order(%s,%s::bigint[]) AS oid", (g.user["id"], requested))["oid"]
    flash("Коды зарезервированы на 30 минут.")
    return redirect(f"/orders/{oid}")


@bp.get("/admin/orders")
@bp.get("/orders")
@access()
def collection():
    admin = g.user["role"] == "admin"
    if request.path.startswith("/admin/") != admin:
        abort(403)
    status = request.args.get("status", "")
    q = request.args.get("q", "").strip()[:80]
    sort = request.args.get("sort", "recent")
    filters = ["TRUE"]
    params = []
    if not admin:
        filters.append("customer_id=%s")
        params.append(g.user["id"])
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
        "SELECT * FROM v_orders WHERE " + " AND ".join(filters) + " ORDER BY " + ordering, params
    )
    return page(
        "orders.html",
        "orders" if admin else "my-orders",
        records=records,
        pager=pager,
        status=status,
        sort=sort,
        q=q,
    )


@bp.get("/admin/orders/<int:oid>")
@bp.get("/orders/<int:oid>")
@access()
def detail(oid):
    admin = g.user["role"] == "admin"
    if request.path.startswith("/admin/") != admin:
        abort(403)
    order = order_or_404(oid)
    items = rows(
        """SELECT i.id,s.name,p.nominal,i.unit_price FROM items i JOIN products p ON p.id=i.product_id
                  JOIN services s ON s.id=p.service_id WHERE i.order_id=%s ORDER BY i.id""",
        (oid,),
    )
    codes = (
        {}
        if admin
        else {
            r["item_id"]: r["token"]
            for r in rows("SELECT * FROM buyer_codes(%s,%s)", (oid, g.user["id"]))
        }
    )
    history = (
        rows(query_file("customer_history"), {"customer_id": order["customer_id"]}) if admin else []
    )
    return page(
        "detail.html",
        "orders" if admin else "my-orders",
        order=order,
        items=items,
        codes=codes,
        history=history,
    )


@bp.post("/orders/<int:oid>/cancel")
@access()
def cancel(oid):
    order_or_404(oid)
    db().execute("SELECT close_order(%s,'cancelled')", (oid,))
    flash("Заказ отменён. Коды освобождены.")
    return redirect(("/admin" if g.user["role"] == "admin" else "") + f"/orders/{oid}")


@bp.post("/admin/orders/<int:oid>/confirm")
@access("admin")
def confirm(oid):
    db().execute("SELECT confirm_order(%s,%s)", (oid, amount(request.form.get("amount"))))
    flash("Оплата подтверждена. Коды доступны покупателю.")
    return redirect(f"/admin/orders/{oid}")


@bp.get("/admin/audit")
@access("admin")
def audit():
    oid = request.args.get("order", "")
    if oid:
        records = rows(query_file("order_audit"), {"order_id": integer(oid)})
        pager = None
    else:
        records, pager = paginate("SELECT * FROM audit_log ORDER BY id DESC", [])
    return page("audit.html", "audit", records=records, pager=pager, oid=oid)
