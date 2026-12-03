from starlette.datastructures import UploadFile
import csv
import io
import re
from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from app.common import form_contract, abort, flash, redirect
from app.common import access, amount, integer, label, one, page, paginate, rows

router = APIRouter()


def stock_page(request, customer=False):
    q = request.query_params.get("q", "").strip()[:80]
    sort = request.query_params.get("sort", "name")
    ordering = {"name": "name,nominal,id", "price": "price,id", "stock": "available,id"}.get(
        sort, "name,nominal,id"
    )
    where = "WHERE (name ILIKE %s OR title ILIKE %s OR region ILIKE %s)" + (" AND active" if customer else "")
    records, pager = paginate(
        request, "SELECT * FROM v_stock " + where + " ORDER BY " + ordering, ("%" + q + "%",) * 3
    )
    return page(
        request,
        "shop.html" if customer else "catalog.html",
        "shop" if customer else "catalog",
        records=records,
        pager=pager,
        q=q,
        sort=sort,
        services=[] if customer else rows(request, "SELECT * FROM services ORDER BY name"),
    )


@router.get("/shop")
def shop(request: Request):
    return stock_page(request, True)


@router.get("/products/{pid:int}")
def detail(request: Request, pid: int):
    product = one(request, "SELECT * FROM v_stock WHERE id=%s AND active", (pid,))
    if not product:
        abort(404)
    return page(request, "product.html", "shop", product=product)


@router.get("/product-images/{pid:int}")
def image(request: Request, pid: int):
    product = one(request, "SELECT image_data,image_type FROM products WHERE id=%s", (pid,))
    if not product or product["image_data"] is None:
        abort(404)
    return Response(bytes(product["image_data"]), media_type=product["image_type"])


@router.get("/admin/catalog", dependencies=[Depends(access("admin"))])
def catalog(request: Request):
    return stock_page(request)


@router.post(
    "/admin/catalog/services",
    dependencies=[Depends(access("admin"))],
    status_code=302,
    openapi_extra=form_contract("op", "id", "name", required=("op",)),
)
def service(request: Request):
    op = request.state.form.get("op")
    if op == "create":
        request.state.conn.execute(
            "INSERT INTO services(name) VALUES (%s)", (label(request.state.form.get("name"), 70),)
        )
    else:
        sid = integer(request.state.form.get("id"))
        if op == "delete":
            changed = request.state.conn.execute("DELETE FROM services WHERE id=%s", (sid,))
        elif op == "update":
            changed = request.state.conn.execute(
                "UPDATE services SET name=%s WHERE id=%s",
                (label(request.state.form.get("name"), 70), sid),
            )
        else:
            abort(400)
        if not changed.rowcount:
            abort(404)
    flash(request, "Справочник партнёров обновлён.")
    return redirect("/admin/catalog")


@router.post(
    "/admin/catalog/products",
    dependencies=[Depends(access("admin"))],
    status_code=302,
    openapi_extra=form_contract(
        "op", "id", "service_id", "nominal", "price", "active", "title", "description", "region", "currency", required=("op",)
    ),
)
def product(request: Request):
    op = request.state.form.get("op")
    if op == "delete":
        changed = request.state.conn.execute(
            "DELETE FROM products WHERE id=%s", (integer(request.state.form.get("id")),)
        )
    else:
        currency = request.state.form.get("currency", "RUB").upper().strip()
        if not re.fullmatch(r"[A-Z]{3}", currency):
            abort(400, "Укажите трёхбуквенный код валюты номинала, например USD.")
        title = request.state.form.get("title", "").strip()
        description = request.state.form.get("description", "").strip()
        if len(title) > 120 or len(description) > 2000:
            abort(400, "Название — до 120 знаков, описание — до 2000.")
        values = (
            integer(request.state.form.get("service_id")),
            amount(request.state.form.get("nominal")),
            amount(request.state.form.get("price")),
            request.state.form.get("active") == "on",
            title, description, label(request.state.form.get("region", "Международный"), 70), currency,
        )
        if op == "create":
            changed = request.state.conn.execute(
                "INSERT INTO products(service_id,nominal,price,active,title,description,region,currency) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", values
            )
        elif op == "update":
            changed = request.state.conn.execute(
                "UPDATE products SET service_id=%s,nominal=%s,price=%s,active=%s,title=%s,description=%s,region=%s,currency=%s WHERE id=%s",
                (*values, integer(request.state.form.get("id"))),
            )
        else:
            abort(400)
    if not changed.rowcount:
        abort(404)
    flash(request, "Каталог обновлён.")
    return redirect("/admin/catalog")


@router.post("/admin/catalog/products/{pid:int}/image", dependencies=[Depends(access("admin"))],
             status_code=302, openapi_extra=form_contract("op", upload=True))
def upload_image(request: Request, pid: int):
    content = media = None
    if request.state.form.get("op") != "delete":
        file = request.state.form.get("file")
        if not isinstance(file, UploadFile):
            abort(400, "Выберите изображение PNG, JPEG или WebP.")
        content = file.file.read()
        if len(content) > 2 * 1024 * 1024:
            abort(413)
        if content.startswith(b"\x89PNG\r\n\x1a\n") and len(content) >= 24:
            media = "image/png"
        elif content.startswith(b"\xff\xd8\xff") and len(content) >= 16:
            media = "image/jpeg"
        elif content.startswith(b"RIFF") and content[8:12] == b"WEBP" and len(content) >= 24:
            media = "image/webp"
        else:
            abort(400, "Поддерживаются изображения PNG, JPEG и WebP.")
    changed = request.state.conn.execute("UPDATE products SET image_data=%s,image_type=%s WHERE id=%s", (content, media, pid))
    if not changed.rowcount:
        abort(404)
    flash(request, "Изображение товара обновлено.")
    return redirect(f"/admin/catalog#product-{pid}")


@router.get("/admin/inventory", dependencies=[Depends(access("admin"))])
def inventory(request: Request):
    products = rows(request, "SELECT * FROM v_stock ORDER BY name,nominal")
    pid = request.query_params.get("product", "")
    params = []
    statement = """SELECT b.id,b.label,b.received_at,s.name,p.nominal,p.currency,p.region,count(c.id) AS quantity
      FROM batches b JOIN products p ON p.id=b.product_id JOIN services s ON s.id=p.service_id
      LEFT JOIN codes c ON c.batch_id=b.id"""
    if pid:
        statement += " WHERE b.product_id=%s"
        params.append(integer(pid))
    records, pager = paginate(
        request,
        statement + " GROUP BY b.id,s.name,p.id ORDER BY b.received_at DESC,b.id DESC",
        params,
    )
    return page(
        request,
        "inventory.html",
        "inventory",
        records=records,
        pager=pager,
        products=products,
        pid=pid,
    )


def parse_codes(file):
    if not isinstance(file, UploadFile):
        abort(400, "Выберите CSV-файл.")
    try:
        reader = csv.reader(
            io.StringIO(file.file.read().decode("utf-8-sig"), newline=""), strict=True
        )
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


@router.post(
    "/admin/inventory",
    dependencies=[Depends(access("admin"))],
    status_code=302,
    openapi_extra=form_contract(
        "product_id", "label", required=("product_id", "label", "file"), upload=True
    ),
)
def upload(request: Request):
    tokens = parse_codes(request.state.form.get("file"))
    result = one(
        request,
        "SELECT import_codes(%s,%s,%s::text[]) AS id",
        (
            integer(request.state.form.get("product_id")),
            label(request.state.form.get("label"), 100),
            tokens,
        ),
    )
    flash(request, f"Принята партия №{result['id']}. Загружено кодов: {len(tokens)}.")
    return redirect("/admin/inventory")
