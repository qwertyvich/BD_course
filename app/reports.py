from flask import Blueprint, abort, flash, redirect, request
from app.common import access, db, one, page, rows
from app.db import query_file

bp = Blueprint("reports", __name__)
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


@bp.get("/admin/reports")
@access("admin")
def reports():
    key = request.args.get("report", "dynamics")
    if key not in REPORTS:
        abort(404)
    data = rows(
        query_file(key),
        {"as_of": one("SELECT now() AS t")["t"]} if key == "expired_orders" else None,
    )
    return page(
        "reports.html",
        "reports",
        reports=REPORTS,
        key=key,
        data=data,
        refreshed=one("SELECT refreshed_at FROM report_clock")["refreshed_at"],
    )


@bp.post("/admin/reports/refresh")
@access("admin")
def refresh():
    db().execute("SELECT refresh_sales()")
    flash("Сводка продаж обновлена.")
    return redirect("/admin/reports")
