import csv
import io
import re
from flask import Blueprint, abort, flash, redirect, request
from app.common import access, amount, db, integer, label, one, page, paginate, rows

bp = Blueprint("catalog", __name__)


def stock_page(customer=False):
    q = request.args.get("q", "").strip()[:80]
    sort = request.args.get("sort", "name")
    ordering = {"name": "name,nominal,id", "price": "price,id", "stock": "available,id"}.get(
        sort, "name,nominal,id"
    )
    where = "WHERE name ILIKE %s" + (" AND active" if customer else "")
    records, pager = paginate(
        "SELECT * FROM v_stock " + where + " ORDER BY " + ordering, ("%" + q + "%",)
    )
    return page(
        "shop.html" if customer else "catalog.html",
        "shop" if customer else "catalog",
        records=records,
        pager=pager,
        q=q,
        sort=sort,
        services=[] if customer else rows("SELECT * FROM services ORDER BY name"),
    )


@bp.get("/shop")
@access("buyer")
def shop():
    return stock_page(True)


@bp.get("/admin/catalog")
@access("admin")
def catalog():
    return stock_page()


@bp.post("/admin/catalog/services")
@access("admin")
def service():
    op = request.form.get("op")
    if op == "create":
        db().execute(
            "INSERT INTO services(name) VALUES (%s)", (label(request.form.get("name"), 70),)
        )
    else:
        sid = integer(request.form.get("id"))
        if op == "delete":
            changed = db().execute("DELETE FROM services WHERE id=%s", (sid,))
        elif op == "update":
            changed = db().execute(
                "UPDATE services SET name=%s WHERE id=%s",
                (label(request.form.get("name"), 70), sid),
            )
        else:
            abort(400)
        if not changed.rowcount:
            abort(404)
    flash("Справочник партнёров обновлён.")
    return redirect("/admin/catalog")


@bp.post("/admin/catalog/products")
@access("admin")
def product():
    op = request.form.get("op")
    if op == "delete":
        changed = db().execute(
            "DELETE FROM products WHERE id=%s", (integer(request.form.get("id")),)
        )
    else:
        values = (
            integer(request.form.get("service_id")),
            amount(request.form.get("nominal")),
            amount(request.form.get("price")),
            request.form.get("active") == "on",
        )
        if op == "create":
            changed = db().execute(
                "INSERT INTO products(service_id,nominal,price,active) VALUES (%s,%s,%s,%s)", values
            )
        elif op == "update":
            changed = db().execute(
                "UPDATE products SET service_id=%s,nominal=%s,price=%s,active=%s WHERE id=%s",
                (*values, integer(request.form.get("id"))),
            )
        else:
            abort(400)
    if not changed.rowcount:
        abort(404)
    flash("Каталог обновлён.")
    return redirect("/admin/catalog")


@bp.get("/admin/inventory")
@access("admin")
def inventory():
    products = rows("SELECT * FROM v_stock ORDER BY name,nominal")
    pid = request.args.get("product", "")
    params = []
    statement = """SELECT b.id,b.label,b.received_at,s.name,p.nominal,count(c.id) AS quantity
      FROM batches b JOIN products p ON p.id=b.product_id JOIN services s ON s.id=p.service_id
      LEFT JOIN codes c ON c.batch_id=b.id"""
    if pid:
        statement += " WHERE b.product_id=%s"
        params.append(integer(pid))
    records, pager = paginate(
        statement + " GROUP BY b.id,s.name,p.id ORDER BY b.received_at DESC,b.id DESC", params
    )
    return page(
        "inventory.html", "inventory", records=records, pager=pager, products=products, pid=pid
    )


def parse_codes(file):
    if not file:
        abort(400, "Выберите CSV-файл.")
    try:
        reader = csv.reader(io.StringIO(file.read().decode("utf-8-sig"), newline=""), strict=True)
        if next(reader, None) != ["code"]:
            abort(400, "Первая строка CSV должна содержать заголовок code.")
        result = []
        seen = set()
        for row in reader:
            if len(row) != 1 or not re.fullmatch("[A-Z0-9][A-Z0-9-]{5,63}", row[0]):
                abort(
                    400,
                    f"Строка {reader.line_num}: ожидается код из 6–64 заглавных латинских букв, цифр или дефисов.",
                )
            if row[0] in seen:
                abort(400, f"Строка {reader.line_num}: код повторяется в файле.")
            result.append(row[0])
            seen.add(row[0])
        if not 1 <= len(result) <= 2000:
            abort(400, "В файле должно быть от 1 до 2000 кодов.")
        return result
    except (UnicodeError, csv.Error):
        abort(400, "Проверьте формат CSV и кодировку UTF-8.")


@bp.post("/admin/inventory")
@access("admin")
def upload():
    tokens = parse_codes(request.files.get("file"))
    result = one(
        "SELECT import_codes(%s,%s,%s::text[]) AS id",
        (integer(request.form.get("product_id")), label(request.form.get("label"), 100), tokens),
    )
    flash(f"Принята партия №{result['id']}. Загружено кодов: {len(tokens)}.")
    return redirect("/admin/inventory")
