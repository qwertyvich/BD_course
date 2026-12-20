"""Корзина хранит только id и количество. Цены сервер всегда читает из БД."""
from decimal import Decimal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from app.common import abort, access, flash, form_contract, integer, one, page, redirect, rows

router = APIRouter(dependencies=[Depends(access("buyer", allow_guest=True))])


def cart_lines(request):
    cart = request.session.get("cart", {})
    products = rows(request, "SELECT * FROM v_stock WHERE id=ANY(%s::bigint[]) ORDER BY id", (list(map(int, cart)),))
    return [dict(p, quantity=cart[str(p["id"])], total=p["price"] * cart[str(p["id"])]) for p in products]


@router.get("/cart")
def cart(request: Request):
    lines = cart_lines(request)
    user = request.state.user
    balance = one(request, "SELECT balance FROM v_wallet_balances WHERE customer_id=%s", (user["id"],))["balance"] if user else Decimal(0)
    return page(request, "cart.html", "cart", lines=lines,
                total=sum((p["total"] for p in lines), Decimal(0)), balance=balance,
                card_available=bool(one(request, "SELECT id FROM payment_cards WHERE active LIMIT 1")))


@router.post("/cart/add", status_code=302,
             responses={200: {"description": "Корзина обновлена: Accept application/json",
                              "content": {"application/json": {"example": {"cart_count": 1, "message": "Товар добавлен в корзину."}}}}},
             openapi_extra=form_contract("product_id", "quantity", required=("product_id",)))
def add(request: Request):
    pid = integer(request.state.form.get("product_id"))
    qty = integer(request.state.form.get("quantity", "1"), 1, 20)
    product = one(request, "SELECT * FROM v_stock WHERE id=%s AND active", (pid,))
    if not product:
        abort(404)
    cart = request.session.get("cart", {}).copy()
    if sum(cart.values()) + qty > 20:
        abort(400, "В корзине может быть не более 20 сертификатов.")
    if cart.get(str(pid), 0) + qty > product["available"]:
        abort(409, "На складе недостаточно кодов этого товара.")
    cart[str(pid)] = cart.get(str(pid), 0) + qty
    request.session["cart"] = cart
    if "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"cart_count": sum(cart.values()), "message": "Товар добавлен в корзину."})
    flash(request, "Товар добавлен в корзину.")
    return redirect("/shop")


@router.post("/cart/update", status_code=302, openapi_extra=form_contract("product_id", "quantity", required=("product_id", "quantity")))
def update(request: Request):
    pid = str(integer(request.state.form.get("product_id")))
    qty = integer(request.state.form.get("quantity"), 0, 20)
    cart = request.session.get("cart", {}).copy()
    if pid not in cart:
        abort(404)
    if sum(cart.values()) - cart[pid] + qty > 20:
        abort(400, "В корзине может быть не более 20 сертификатов.")
    if qty:
        cart[pid] = qty
    else:
        cart.pop(pid)
    request.session["cart"] = cart
    return redirect("/cart")
