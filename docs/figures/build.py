# -*- coding: utf-8 -*-
"""Build ER diagrams from schema.json; render PNGs with Playwright and local Chrome."""
from pathlib import Path
import argparse
import json
from xml.etree import ElementTree as ET

OUT = Path(__file__).resolve().parent
INK = "#172824"
MUTED = "#40534e"
ACCENT = "#285347"
LINE = "#536a63"
FONT = "Arial, sans-serif"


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


def physical_table(svg,name,x,y,*,width=410,reference=False):
    model=json.loads((OUT/'schema.json').read_text())[name]
    fields=model['columns'][:1] if reference else model['columns']
    group=element(svg,'g',data_table=name,data_reference='true' if reference else 'false')
    height=56+29*len(fields)
    element(group,'rect',x=x,y=y,width=width,height=height,fill='white')
    element(group,'rect',x=x,y=y,width=width,height=44,fill='#e6efeb')
    border={'stroke_dasharray':'7 4'} if reference else {}
    element(group,'rect',x=x,y=y,width=width,height=height,fill='none',stroke=ACCENT,stroke_width=1.8,**border)
    label(group,x+12,y+30,name+(' (ссылка)' if reference else ''),24,weight=700)
    unique=[key for key in model['keys'] if key['type']=='UNIQUE']
    for i,field in enumerate(fields):
        markers=[]
        for key in model['keys']:
            if field['column_name'] in key['columns']:
                if key['type']=='PRIMARY KEY':markers.insert(0,'PK')
                elif key['type']=='FOREIGN KEY':markers.append('FK')
                elif key['type']=='UNIQUE':markers.append('U'+str(unique.index(key)+1))
        label(group,x+10,y+69+i*29,'/'.join(markers),15,weight=700,color=MUTED)
        text=field['column_name']+(' ?' if field['nullable'] else '')
        node=label(group,x+69,y+69+i*29,text,21)
        node.set('data-column',field['column_name'])
        label(group,x+width-12,y+69+i*29,field['data_type'],20,anchor='end',color=MUTED)
    return height


def model_legend(svg,y):
    label(svg,20,y,'PK — первичный ключ; FK — внешний; U1/U2 — группы UNIQUE одной таблицы.',19,color=MUTED)
    label(svg,20,y+28,'? — допускается NULL. Пунктирная рамка — ссылка на другой лист модели.',19,color=MUTED)
    label(svg,20,y+56,'Стрелки: родитель → дочерняя таблица; подпись — число дочерних записей.',19,color=MUTED)


def model_links(svg,links):
    for d,x,y,text in links:
        connector(svg,d)
        label(svg,x,y,text,18,anchor='middle',color=MUTED)


def catalog_model():
    s=canvas(900,850,'Полная ER-модель каталога и склада','Все атрибуты services, products, batches и codes с типами и ключами.')
    model_links(s,[('M430 80 H470',450,68,'0..*'),('M675 400 V425 H225 V450',450,413,'0..*'),('M430 520 H450 V620 H470',451,555,'0..*')])
    physical_table(s,'services',20,25)
    physical_table(s,'products',470,25)
    physical_table(s,'batches',20,450)
    physical_table(s,'codes',470,550)
    label(s,20,735,'products: U1 = (service_id, nominal, currency, region).',20)
    model_legend(s,775)
    return s


def sales_model():
    s=canvas(900,1120,'Полная ER-модель заказа и выдачи','Все поля покупателей, заказов, позиций, резервов, платежей и выдач.')
    model_links(s,[
      ('M430 110 H470',450,97,'0..*'),
      ('M675 284 V380',700,338,'1..*'),
      ('M470 215 H450 V350 H225 V380',340,338,'0..1'),
      ('M430 929 H445 V480 H470',445,815,'0..*'),
      ('M675 552 V650',700,612,'0..1'),
      ('M675 885 V822',700,862,'0..*'),
      ('M470 710 H430',450,695,'0..1'),
    ])
    for name,x,y,reference in [
      ('customers',20,25,False),('orders',470,25,False),
      ('payments',20,380,False),('items',470,380,False),
      ('issues',20,650,False),('reservations',470,650,False),
      ('products',20,885,True),('codes',470,885,True)]:
        physical_table(s,name,x,y,reference=reference)
    label(s,20,1000,'code_id уникален среди резервов с released_at IS NULL (частичный индекс).',19)
    model_legend(s,1030)
    return s


def finance_model():
    s=canvas(900,1050,'Полная ER-модель переводов и баланса','Все поля платёжных реквизитов, пополнений и денежного журнала.')
    model_links(s,[
      ('M225 110 V240',249,188,'0..*'),
      ('M675 200 V110',700,171,'0..*'),
      ('M470 315 H430',450,302,'0..*'),
      ('M20 80 H5 V600 H450 V650',150,588,'0..*'),
      ('M225 499 V550 H350 V650',372,620,'0..1'),
      ('M880 80 H895 V600 H600 V650',750,588,'0..1'),
    ])
    for name,x,y,reference in [('customers',20,25,True),('orders',470,25,True),
      ('topups',20,240,False),('payment_cards',470,200,False),('wallet_entries',260,650,False)]:
        physical_table(s,name,x,y,reference=reference)
    label(s,20,925,'Для wallet_entries задан ровно один источник: topup_id либо order_id.',20)
    model_legend(s,960)
    return s


def data_model():
    s=canvas(1900,1860,'Полная ER-диаграмма: 13 таблиц, 67 атрибутов','Сводный лист для увеличения. В записке модель разделена на три печатных листа.')
    positions={
      'services':(20,25),'products':(620,25),'customers':(1220,25),
      'batches':(20,500),'items':(620,500),'orders':(1220,500),
      'codes':(20,900),'reservations':(620,900),'payments':(1220,900),
      'payment_cards':(20,1250),'issues':(620,1250),'topups':(1220,1250),
      'wallet_entries':(620,1560),
    }
    model_links(s,[
      ('M580 80 H620',600,67,'0..*'),
      ('M620 300 H600 V450 H300 V500',440,438,'0..*'),
      ('M300 672 V900',324,800,'0..*'),
      ('M1780 150 H1840 V570 H1780',1840,390,'0..*'),
      ('M620 270 H600 V580 H620',600,455,'0..*'),
      ('M1220 600 H1180',1200,587,'1..*'),
      ('M1500 759 V900',1525,837,'0..1'),
      ('M900 672 V900',925,800,'0..1'),
      ('M580 980 H620',600,967,'0..*'),
      ('M900 1072 V1250',925,1170,'0..1'),
      ('M1500 284 V400 H1860 V1370 H1780',1860,1160,'0..*'),
      ('M20 1360 H5 V800 H1500 V759',360,787,'0..*'),
      ('M580 1360 H600 V1150 H1500 V1250',1420,1140,'0..*'),
      ('M1780 1410 H1820 V1650 H1180',1500,1638,'0..1'),
      ('M1220 700 H1200 V1600 H1180',1200,1550,'0..1'),
      ('M1220 170 H1190 V1530 H900 V1560',1190,1480,'0..*'),
    ])
    for name,(x,y) in positions.items():physical_table(s,name,x,y,width=560)
    model_legend(s,1795)
    label(s,1040,1824,'Печатные листы: er-catalog.svg, er-sales.svg, er-finance.svg.',20)
    return s


def save(name, svg):
    path=OUT / f'{name}.svg'
    tree=ET.ElementTree(svg);ET.indent(tree)
    tree.write(path,encoding='utf-8',xml_declaration=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--svg-only', action='store_true')
    args = parser.parse_args()
    diagrams = {
        'er': data_model(),
        'er-catalog': catalog_model(),
        'er-sales': sales_model(),
        'er-finance': finance_model(),
    }
    for name, svg in diagrams.items():
        save(name, svg)
    if not args.svg_only:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                channel='chrome', headless=True, args=['--disable-gpu'])
            for name, svg in diagrams.items():
                page = browser.new_page(
                    viewport={'width': int(svg.get('width')),
                              'height': int(svg.get('height'))},
                    device_scale_factor=3)
                page.set_content('<html><body style="margin:0">'
                                 + ET.tostring(svg, encoding='unicode')
                                 + '</body></html>')
                page.evaluate('document.fonts.ready')
                page.evaluate('new Promise(resolve => requestAnimationFrame(() => '
                              'requestAnimationFrame(resolve)))')
                page.screenshot(path=str(OUT / (name + '.png')),
                                animations='disabled')
                page.close()
            browser.close()
    print(f'Построено ER-схем: {len(diagrams)}')


if __name__ == '__main__':
    main()
