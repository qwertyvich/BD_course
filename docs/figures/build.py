"""Build printable SVG diagrams and corresponding PNGs. Requires Python 3, Playwright and a local Chrome/Chromium."""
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


def text_lines(svg, x, y, lines, size=23, anchor='middle', gap=31):
    for i, line in enumerate(lines):
        label(svg, x, y+i*gap, line, size, anchor=anchor)


def box(svg, x, y, w, h, lines, *, rounded=False):
    element(svg, 'rect', x=x, y=y, width=w, height=h, rx=12 if rounded else 0,
            fill='white', stroke=INK, stroke_width=2)
    text_lines(svg, x+w/2, y+h/2-(len(lines)-1)*15+7, lines)


def path(svg, d, text=None, x=0, y=0):
    connector(svg, d)
    if text:
        # Белая подложка не даёт линии проходить через подпись.
        width = max(len(t) for t in text.split('\n')) * 11.4 + 12
        element(svg, 'rect', x=x-width/2, y=y-23, width=width,
                height=29*len(text.split('\n')), fill='white')
        text_lines(svg, x, y, text.split('\n'), size=21, gap=28)


def context():
    s=canvas(900,720,'Контекст системы продажи сертификатов','Покупатель и администратор обмениваются документами с системой.')
    box(s,320,200,260,170,['0','Управлять продажами','сертификатов'],rounded=True)
    box(s,20,220,210,110,['Покупатель'])
    box(s,670,220,210,110,['Администратор'])
    path(s,'M230 245 H320')
    path(s,'M320 310 H230')
    path(s,'M670 245 H580')
    path(s,'M580 310 H670')
    text_lines(s,180,145,['Корзина; регистрация;','сообщение об оплате'],size=21,gap=29)
    text_lines(s,720,145,['Товары; CSV; реквизиты;','подтверждение перевода'],size=21,gap=29)
    text_lines(s,180,425,['Каталог; реквизиты; баланс;','статус заказа и коды'],size=21,gap=29)
    text_lines(s,720,425,['Остатки; заказы;','отчёты; ошибки'],size=21,gap=29)
    text_lines(s,450,565,['Граница системы: учёт, резерв, подтверждение и выдача.',
        'Платёжный шлюз и погашение сертификата у партнёра',
        'находятся вне учебного проекта.'],size=23,gap=38)
    return s


def functions():
    s=canvas(900, 960, 'Декомпозиция функций системы', 'Четыре основные функции связаны с пользовательскими сценариями.')
    box(s, 225, 20, 450, 90, ['Управлять продажами сертификатов'])
    labels=[['1 Вести каталог','Партнёры; номиналы; цены'], ['2 Принимать партии','Проверка CSV; склад кодов'], ['3 Исполнять заказы','Резерв; перевод / баланс; выдача; отмена'], ['4 Формировать отчёты','Остатки; оборот; аудит']]
    for i,lines in enumerate(labels):
        y=180+i*180
        box(s,210,y,660,108,lines,rounded=True)
        path(s,f'M225 65 H65 V{y+54} H210')
    return s


def dfd():
    s=canvas(900, 1130, 'Потоки данных первого уровня', 'Процессы, хранилища и направления передачи данных; внешние сущности показаны на контекстной схеме.')
    processes=[(20,40, ['1 Вести','каталог']), (20,300,['2 Принимать','партии']), (20,560,['3 Исполнять','заказы']), (20,850,['4 Формировать','отчёты'])]
    for x,y,lines in processes: box(s,x,y,290,115,lines,rounded=True)
    stores=[(550,40,['D1 Справочники','services, products']), (550,300,['D2 Склад','batches, codes']), (550,560,['D3 Продажи','Заказы и позиции','Резервы; оплата; выдача']), (550,850,['D4 Аудит','audit_log'])]
    for x,y,lines in stores:
        box(s,x,y,330,140,[''])
        text_lines(s,x+184,y+70-(len(lines)-1)*15+7,lines,size=22)
        element(s,'path',d=f'M{x+38} {y} V{y+140}',stroke=INK,stroke_width=2)
    path(s,'M310 80 H550','Номиналы и цены',430,65)
    path(s,'M550 151 H410 V330 H310','Номинал партии',430,240)
    path(s,'M310 380 H550','Партия и коды',430,365)
    path(s,'M550 440 H445 V595 H310','Свободные коды',444,495)
    path(s,'M310 650 H550','Заказ и операции',430,635)
    path(s,'M715 700 V850','События',770,790)
    path(s,'M550 650 H495 V892 H310','Операции',435,830)
    path(s,'M550 930 H310','История',430,915)
    text_lines(s,450,1060,['Показан внутренний фрагмент потоков; участники — на рисунке Б.1.', 'D3 включает topups и wallet_entries; дневной итог — daily_sales.'],size=21,gap=31)
    return s


def flow(title, steps):
    height=90+len(steps)*128
    s=canvas(900,height,title,title)
    for i,(role,lines) in enumerate(steps):
        y=25+i*128
        label(s,35,y+42,role,22)
        box(s,260,y,600,88,lines,rounded=True)
        if i < len(steps)-1: path(s,f'M560 {y+88} V{y+128}')
    return s


def order_states():
    s=canvas(900,750,'Состояния заказа','Только pending может перейти в paid, cancelled или expired.')
    box(s,270,25,360,110,['pending','Ожидает оплаты'],rounded=True)
    for x,lines in [(20,['paid','Оплачен и выдан']),(325,['cancelled','Отменён']),(630,['expired','Срок истёк'])]:
        box(s,x,400,250,110,lines,rounded=True)
    path(s,'M315 135 V220 H145 V400','Подтверждённый\nперевод / баланс',160,270)
    path(s,'M450 135 V400','Отмена до\nсообщения об оплате',450,295)
    path(s,'M585 135 V220 H755 V400','Срок истёк;\nперевод не заявлен',737,270)
    text_lines(s,450,605,['При submitted_at ≠ NULL заказ ожидает решения администратора.', 'Автоматическое истечение и отмена покупателем запрещены.', 'paid сохраняет резерв; cancelled и expired освобождают код.'],size=23,gap=38)
    return s


def code_states():
    s=canvas(900,790,'Состояние экземпляра сертификата','Состояние вычисляется из резерва и выдачи; отдельного codes.status нет.')
    box(s,220,25,460,105,['Свободен','Нет незакрытого резерва'],rounded=True)
    box(s,220,290,460,105,['Зарезервирован','Резерв есть, выдачи нет'],rounded=True)
    box(s,220,570,460,105,['Выдан','Резерв и факт выдачи есть'],rounded=True)
    path(s,'M450 130 V290','place_order',450,215)
    path(s,'M450 395 V570','confirm_order',450,490)
    path(s,'M220 345 H55 V78 H220','close_order\nосвобождает код',155,215)
    text_lines(s,450,745,['Выданный код повторно в продажу не возвращается.'],size=23)
    return s


def architecture():
    s=canvas(900,900,'Архитектура приложения','Браузер, единый сервер, PostgreSQL и обработчик срока.')
    box(s,200,20,500,100,['Браузер','Покупатель / администратор'])
    box(s,100,250,700,150,['Веб-приложение','Сессия; формы; права; HTML; отчёты'])
    path(s,'M370 120 V250','HTTP: GET / POST',320,193)
    path(s,'M540 250 V120','HTML / ошибка',610,193)
    box(s,80,610,500,150,['PostgreSQL','Данные; функции; триггеры; аудит','Представления; индексы'])
    box(s,650,600,230,160,['Обработчик','срока','резерва'])
    path(s,'M330 400 V610','SQL и параметры; транзакция',330,515)
    path(s,'M650 690 H580','SQL',615,680)
    text_lines(s,450,845,['Инициализатор схемы работает при запуске Compose.', 'Он единственный получает пароль владельца БД.'],size=23,gap=33)
    return s


def deployment():
    s=canvas(900,900,'Развёртывание на MacBook','Четыре сервиса Compose; PostgreSQL доступен только внутри сети.')
    box(s,20,15,860,850,[''],rounded=False)
    label(s,50,55,'MacBook · Docker Desktop · проект fikus-course',25,weight=700)
    box(s,240,100,420,90,['Браузер: localhost:8010'])
    box(s,240,300,420,100,['web · FastAPI / Uvicorn','Порт контейнера 8000'])
    path(s,'M450 190 V300','127.0.0.1:8010',450,253)
    box(s,40,540,230,110,['init','Миграции и данные'])
    box(s,345,540,230,110,['db','PostgreSQL 17'])
    box(s,650,540,210,110,['expiry','Проверка сроков'])
    path(s,'M450 400 V540','store_app',450,483)
    path(s,'M270 600 H345')
    path(s,'M650 600 H575')
    box(s,280,750,360,80,['Том pgdata: данные БД'])
    path(s,'M460 650 V750')
    return s


def wallet_sequence():
    s=canvas(900,810,'Конкурентное списание с баланса','Два заказа стоимостью 100 рублей каждый при балансе 100 рублей.')
    box(s,20,20,250,95,['Соединение А','Заказ 1: 100 ₽'])
    box(s,330,20,240,95,['customers','Покупатель 7'])
    box(s,630,20,250,95,['Соединение Б','Заказ 2: 100 ₽'])
    for x in [145,450,755]:element(s,'path',d=f'M{x} 115 V730',stroke='#8a9a94',stroke_width=2,stroke_dasharray='5 5')
    for x1,x2,y,text in [(145,450,180,'FOR UPDATE покупателя'),(755,450,270,'Запрашивает ту же строку'),(450,755,360,'Ожидание'),(145,450,450,'Расход −100; выдача; COMMIT'),(450,755,540,'Блокировка получена'),(755,450,630,'Новый SUM = 0; отказ; ROLLBACK')]:
        connector(s,f'M{x1} {y} H{x2}');label(s,(x1+x2)/2,y-13,text,20,anchor='middle')
    text_lines(s,450,770,['Один платёж и одна выдача; итоговый баланс 0 ₽.'],size=23)
    return s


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


def model_legend(svg,y,width=900):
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
    model_legend(s,1795,width=1900)
    label(s,1040,1824,'Печатные листы: er-catalog.svg, er-sales.svg, er-finance.svg.',20)
    return s


def save(name, svg):
    path=OUT / f'{name}.svg'
    tree=ET.ElementTree(svg);ET.indent(tree)
    tree.write(path,encoding='utf-8',xml_declaration=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--svg-only',action='store_true')
    args=parser.parse_args()
    diagrams={
        'er':data_model(), 'er-catalog':catalog_model(), 'er-sales':sales_model(), 'er-finance':finance_model(), 'concurrency':sequence(), 'wallet-concurrency':wallet_sequence(), 'context':context(),
        'functions':functions(), 'dfd':dfd(), 'order-states':order_states(),
        'code-states':code_states(), 'architecture':architecture(), 'deployment':deployment(),
        'sale-process':flow('Процесс оформления и выдачи',[
            ('Покупатель',['Добавить карты в корзину; оформить заказ']),
            ('Веб-сервер',['Проверить доступ, CSRF и корзину']),
            ('PostgreSQL',['Занять продукты; найти свободные коды', 'Записать заказ, позиции и резервы']),
            ('Администратор',['Проверить перевод и подтвердить сумму']),
            ('PostgreSQL',['Занять заказ; проверить срок и сумму', 'Записать платёж и выдачи; статус paid']),
            ('Покупатель',['Открыть свой заказ и получить коды'])]),
        'wallet-process':flow('Процесс пополнения и оплаты с баланса',[
            ('Покупатель',['Войти; указать сумму; получить реквизиты']),
            ('Покупатель',['Отметить перевод кнопкой «Я оплатил»']),
            ('Администратор',['Проверить перевод; подтвердить точную сумму']),
            ('PostgreSQL',['Зафиксировать пополнение и приход в журнал']),
            ('Покупатель',['Оплатить заказ с баланса']),
            ('PostgreSQL',['Занять покупателя; проверить SUM(amount)', 'Записать расход, платёж и выдачи'])]),
        'import-process':flow('Процесс приёмки партии',[
            ('Администратор',['Выбрать номинал и файл CSV']),
            ('Веб-сервер',['Проверить заголовок, UTF-8, формат', 'Количество строк и дубли внутри файла']),
            ('PostgreSQL',['Создать партию и вставить все коды']),
            ('PostgreSQL',['Ошибка UNIQUE / FK / CHECK: откат', 'Успех: COMMIT всей партии']),
            ('Веб-сервер',['Показать номер партии или причину отказа'])]),
        'close-process':flow('Процесс отмены и истечения срока',[
            ('Инициатор',['Покупатель / администратор / expiry']),
            ('Веб-сервер',['Для ручной отмены проверить владельца']),
            ('PostgreSQL',['Занять строку заказа FOR UPDATE', 'Проверить pending и причину закрытия']),
            ('PostgreSQL',['Освободить резервы; закрыть заказ', 'При любой ошибке откатить всё']),
            ('Наблюдатель',['Код снова доступен для нового заказа'])]),
    }
    for name,svg in diagrams.items(): save(name,svg)
    if not args.svg_only:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b=p.chromium.launch(channel='chrome',headless=True,args=['--disable-gpu'])
            for name in diagrams:
                svg=diagrams[name]
                page=b.new_page(viewport={'width':int(svg.get('width')),'height':int(svg.get('height'))},device_scale_factor=3)
                page.set_content('<html><body style="margin:0">'+ET.tostring(svg,encoding='unicode')+'</body></html>');page.evaluate('document.fonts.ready')
                page.evaluate('new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
                page.wait_for_timeout(200)
                page.screenshot(path=str(OUT/(name+'.png')),animations='disabled')
                page.close()
            b.close()
    print(f'Построено схем: {len(diagrams)}')


if __name__=='__main__':main()
