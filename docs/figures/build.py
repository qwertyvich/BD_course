"""Build printable SVG diagrams and corresponding PNGs. Requires Python 3 and Inkscape."""
from pathlib import Path
from subprocess import run
from xml.etree import ElementTree as ET

OUT = Path(__file__).resolve().parent
INK = "#172824"
MUTED = "#40534e"
ACCENT = "#285347"
LINE = "#536a63"
FONT = "DejaVu Sans, Arial, sans-serif"


def element(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {key.replace("_", "-"): str(value)
                                      for key, value in attrs.items()})


def label(svg, x, y, value, size=17, *, weight=400, anchor="start", color=INK):
    node = element(svg, "text", x=x, y=y, font_family=FONT, font_size=size,
                   font_weight=weight, text_anchor=anchor, fill=color)
    node.text = value
    return node


def canvas(w, h, title, description):
    svg = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "width": str(w),
                             "height": str(h), "viewBox": f"0 0 {w} {h}",
                             "role": "img", "aria-labelledby": "title desc"})
    element(svg, "title", id="title").text = title
    element(svg, "desc", id="desc").text = description
    defs = element(svg, "defs")
    marker = element(defs, "marker", id="end", markerUnits="userSpaceOnUse",
                     markerWidth=10, markerHeight=10, refX=9, refY=5,
                     orient="auto", viewBox="0 0 10 10")
    element(marker, "path", d="M 0 0 L 10 5 L 0 10 Z", fill=LINE)
    element(svg, "rect", width=w, height=h, fill="white")
    return svg


def connector(svg, path, *, dashed=False):
    attrs = {"stroke_dasharray": "6 4"} if dashed else {}
    element(svg, "path", d=path, fill="none", stroke=LINE, stroke_width=1.9,
            stroke_linejoin="round", marker_end="url(#end)", **attrs)


def table(svg, x, y, name, fields):
    w = 202
    h = 35 + 24 * len(fields) + 8
    element(svg, "rect", x=x, y=y, width=w, height=h, fill="white")
    element(svg, "rect", x=x, y=y, width=w, height=34, fill="#e6efeb")
    element(svg, "rect", x=x, y=y, width=w, height=h, fill="none",
            stroke=ACCENT, stroke_width=1.7)
    label(svg, x+11, y+24, name, 20, weight=700)
    for i, (key, field) in enumerate(fields):
        top = y + 56 + 24 * i
        if key:
            label(svg, x+10, top, key, 13, weight=700, color=MUTED)
        label(svg, x+62, top, field, 17)


def data_model():
    svg = canvas(760, 634, "Связи десяти предметных таблиц",
                 "Стрелки ведут от родительской записи к зависимой. Подписи рядом со "
                 "стрелками указывают количество дочерних записей для одного родителя.")
    # Each tuple describes the parent-to-child path and the multiplicity at its end.
    links = [
        ("M210 45 H278", 244, 36, "0..*"),           # customer → orders
        ("M480 45 H548", 514, 36, "0..1"),          # order → payment
        ("M379 103 V149", 410, 131, "1..*"),        # order → items
        ("M109 216 V295", 139, 268, "0..*"),        # service → products
        ("M210 341 H244 V202 H278", 245, 188, "0..*"),  # product → items
        ("M379 264 V295", 409, 287, "0..*"),        # item → reservation history
        ("M480 341 H548", 514, 332, "0..1"),        # reservation → issue
        ("M109 386 V478", 139, 443, "0..*"),        # product → batches
        ("M210 521 H278", 244, 512, "0..*"),        # batch → codes
        ("M379 478 V434", 411, 463, "0..*"),        # code → reservation history
    ]
    for path, x, y, cardinality in links:
        connector(svg, path)
        label(svg, x, y, cardinality, 16, anchor="middle", color=MUTED)
    table(svg, 8, 12, "customers", [("PK", "id")])
    table(svg, 278, 12, "orders", [("PK", "id"), ("FK", "customer_id")])
    table(svg, 548, 12, "payments", [("PK/FK", "order_id")])
    table(svg, 8, 149, "services", [("PK", "id")])
    table(svg, 278, 149, "items", [("PK", "id"), ("FK", "order_id"), ("FK", "product_id")])
    table(svg, 8, 295, "products", [("PK", "id"), ("FK", "service_id")])
    table(svg, 278, 295, "reservations",
          [("PK", "id"), ("FK", "item_id"), ("FK", "code_id"), ("", "released_at")])
    table(svg, 548, 295, "issues", [("PK/FK", "reservation_id")])
    table(svg, 8, 478, "batches", [("PK", "id"), ("FK", "product_id")])
    table(svg, 278, 478, "codes", [("PK", "id"), ("FK", "batch_id")])
    label(svg, 8, 602, "PK — первичный ключ. FK — внешний ключ.", 16, color=MUTED)
    label(svg, 8, 626, "Стрелка ведёт к дочерней таблице. Кратность указана для одного родителя.", 16,
          color=MUTED)
    return svg


def sequence():
    svg = canvas(760, 419, "Резервирование последнего кода",
                 "Соединение Б ожидает освобождения строки продукта. Когда А "
                 "фиксирует резерв, следующий запрос Б видит нулевой остаток.")
    for x, left, width, name, sub in [
        (102, 4, 196, "Соединение А", "Первый заказ"),
        (372, 280, 184, "PostgreSQL", "Строка продукта"),
        (656, 554, 204, "Соединение Б", "Второй заказ"),
    ]:
        element(svg, "rect", x=left, y=5, width=width, height=57, fill="#e6efeb",
                stroke=ACCENT, stroke_width=1.6)
        label(svg, x, 29, name, 19, weight=700, anchor="middle")
        label(svg, x, 51, sub, 16, anchor="middle", color=MUTED)
        element(svg, "path", d=f"M{x} 62 V403", stroke="#8a9a94",
                stroke_width=1.6, stroke_dasharray="4 4")
    # The central activation spans the time A owns its product-row lock.
    element(svg, "rect", x=366, y=96, width=12, height=158,
            fill="#d3e2db", stroke=ACCENT, stroke_width=1.2)
    for x1, x2, y, content, dashed in [
        (102, 366, 96, "Захватывает блокировку", False),
        (656, 378, 147, "Запрашивает ту же строку", False),
        (378, 656, 198, "Ожидание блокировки", True),
        (102, 366, 254, "Сохраняет резерв, COMMIT", False),
        (372, 656, 305, "Блокировка получена", True),
        (656, 372, 356, "Ищет свободный код", False),
        (372, 656, 405, "Кодов нет. Ошибка и откат", True),
    ]:
        connector(svg, f"M{x1} {y} H{x2}", dashed=dashed)
        label(svg, (x1+x2)/2, y-9, content, 16, anchor="middle")
    return svg


def save(name, svg):
    path = OUT / f"{name}.svg"
    tree = ET.ElementTree(svg)
    ET.indent(tree)
    tree.write(path, encoding="utf-8", xml_declaration=True)
    run(["inkscape", str(path), "--export-width=2280",
         f"--export-filename={OUT / (name + '.png')}"], check=True)


if __name__ == "__main__":
    save("er", data_model())
    save("concurrency", sequence())
