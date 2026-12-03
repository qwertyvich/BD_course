"""Реквизиты администратора и подтверждаемое пополнение баланса."""
import re

from fastapi import APIRouter, Depends, Request
from app.common import abort, access, amount, flash, form_contract, integer, label, one, page, paginate, redirect, rows

router = APIRouter()


@router.get("/balance", dependencies=[Depends(access("buyer"))])
def balance(request: Request):
    uid = request.state.user["id"]
    entries, pager = paginate(request, "SELECT * FROM wallet_entries WHERE customer_id=%s ORDER BY id DESC", (uid,))
    return page(request, "balance.html", "balance",
                balance=one(request, "SELECT balance FROM v_wallet_balances WHERE customer_id=%s", (uid,))["balance"],
                entries=entries, pager=pager,
                topups=rows(request, "SELECT * FROM topups WHERE customer_id=%s ORDER BY id DESC LIMIT 10", (uid,)))


@router.post("/topups", dependencies=[Depends(access("buyer"))], status_code=302,
             openapi_extra=form_contract("amount", required=("amount",)))
def create(request: Request):
    result = one(request, "SELECT create_topup(%s,%s) AS id", (request.state.user["id"], amount(request.state.form.get("amount"))))
    return redirect(f"/topups/{result['id']}")


def topup_or_404(request, tid):
    record = one(request, "SELECT t.*,c.name AS customer FROM topups t JOIN customers c ON c.id=t.customer_id WHERE t.id=%s", (tid,))
    if not record or (request.state.user["role"] != "admin" and record["customer_id"] != request.state.user["id"]):
        abort(404)
    return record


@router.get("/topups/{tid:int}", dependencies=[Depends(access("buyer"))])
@router.get("/admin/topups/{tid:int}", dependencies=[Depends(access("admin"))])
def detail(request: Request, tid: int):
    record = topup_or_404(request, tid)
    return page(request, "topup.html", "payments" if request.state.user["role"] == "admin" else "balance",
                topup=record, card=one(request, "SELECT * FROM payment_cards WHERE id=%s", (record["card_id"],)))


@router.post("/topups/{tid:int}/submitted", dependencies=[Depends(access("buyer"))],
             status_code=302, openapi_extra=form_contract())
def submitted(request: Request, tid: int):
    topup_or_404(request, tid)
    request.state.conn.execute("SELECT submit_topup(%s)", (tid,))
    flash(request, "Пополнение отправлено на проверку.")
    return redirect(f"/topups/{tid}")


@router.get("/admin/topups", dependencies=[Depends(access("admin"))])
def collection(request: Request):
    records, pager = paginate(request, "SELECT t.*,c.name AS customer FROM topups t JOIN customers c ON c.id=t.customer_id ORDER BY (t.status IN ('pending','submitted')) DESC,t.id DESC", ())
    return page(request, "topups.html", "payments", records=records, pager=pager)


@router.post("/admin/topups/{tid:int}/confirm", dependencies=[Depends(access("admin"))],
             status_code=302, openapi_extra=form_contract("amount", required=("amount",)))
def confirm(request: Request, tid: int):
    request.state.conn.execute("SELECT confirm_topup(%s,%s)", (tid, amount(request.state.form.get("amount"))))
    flash(request, "Пополнение подтверждено. Средства зачислены на баланс.")
    return redirect(f"/admin/topups/{tid}")


@router.post("/admin/topups/{tid:int}/reject", dependencies=[Depends(access("admin"))],
             status_code=302, openapi_extra=form_contract())
def reject(request: Request, tid: int):
    request.state.conn.execute("SELECT reject_topup(%s)", (tid,))
    flash(request, "Пополнение отклонено.")
    return redirect(f"/admin/topups/{tid}")


@router.get("/admin/cards", dependencies=[Depends(access("admin"))])
def cards(request: Request):
    return page(request, "cards.html", "cards", records=rows(request, "SELECT * FROM payment_cards ORDER BY id"))


@router.post("/admin/cards", dependencies=[Depends(access("admin"))], status_code=302,
             openapi_extra=form_contract("op", "id", "label", "bank", "recipient", "number", "active", required=("op",)))
def save_card(request: Request):
    form = request.state.form
    op = form.get("op")
    if op == "delete":
        result = request.state.conn.execute("DELETE FROM payment_cards WHERE id=%s", (integer(form.get("id")),))
    else:
        number = re.sub(r"[ -]", "", form.get("number", ""))
        if not re.fullmatch(r"[0-9]{16,19}", number):
            abort(400, "Номер карты должен содержать 16–19 цифр.")
        values = (label(form.get("label"), 70), label(form.get("bank"), 70), label(form.get("recipient"), 100), number, form.get("active") == "on")
        if op == "create":
            result = request.state.conn.execute("INSERT INTO payment_cards(label,bank,recipient,number,active) VALUES(%s,%s,%s,%s,%s)", values)
        elif op == "update":
            result = request.state.conn.execute("UPDATE payment_cards SET label=%s,bank=%s,recipient=%s,number=%s,active=%s WHERE id=%s", (*values, integer(form.get("id"))))
        else:
            abort(400)
    if not result.rowcount:
        abort(404)
    flash(request, "Реквизиты сохранены.")
    return redirect("/admin/cards")
