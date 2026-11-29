from fastapi import APIRouter, Depends, Request
from app.common import form_contract, abort, flash, redirect
from app.common import access, one, page, rows
from app.db import query_file

router = APIRouter()
REPORTS = {
    "dynamics": ("Продажи по дням", ["Дата", "Оборот, ₽", "Оплаты", "Изменение за день, ₽"]),
    "ranking": (
        "Рейтинг номиналов",
        ["Место", "Партнёр", "Номинал, ₽", "Выдано", "Оборот, ₽", "Доля, %"],
    ),
    "stock": ("Остатки по номиналам", ["Партнёр", "Номинал, ₽", "Свободно", "В резерве", "Выдано"]),
    "repeat_buyers": (
        "Повторные покупки",
        ["Покупатель", "Электронная почта", "Покупки", "Оборот, ₽"],
    ),
    "inactive_buyers": ("Покупатели без заказов", ["Покупатель", "Электронная почта"]),
    "fulfillment": ("Ожидание выдачи", ["Партнёр", "Выдано", "Среднее время, мин"]),
    "expired_orders": ("Просроченные заказы", ["Заказ", "Срок резерва"]),
}


@router.get("/admin/reports", dependencies=[Depends(access("admin"))])
def reports(request: Request):
    key = request.query_params.get("report", "dynamics")
    if key not in REPORTS:
        abort(404)
    data = rows(
        request,
        query_file(key),
        {"as_of": one(request, "SELECT now() AS t")["t"]} if key == "expired_orders" else None,
    )
    return page(
        request,
        "reports.html",
        "reports",
        reports=REPORTS,
        key=key,
        data=data,
        refreshed=one(request, "SELECT refreshed_at FROM report_clock")["refreshed_at"],
    )


@router.post(
    "/admin/reports/refresh",
    dependencies=[Depends(access("admin"))],
    status_code=302,
    openapi_extra=form_contract(),
)
def refresh(request: Request):
    request.state.conn.execute("SELECT refresh_sales()")
    flash(request, "Сводка продаж обновлена.")
    return redirect("/admin/reports")
