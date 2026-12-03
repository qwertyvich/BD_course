"""Общие средства оформления DOCX по ГОСТ 7.32–2017.

Структура текста находится в note_content.py. Данные эксперимента читаются
из results.json: таблица в записке не содержит вручную переписанных времён.
"""
from pathlib import Path
import re
import json
from docx import Document
from docx.shared import Mm, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

ROOT = Path(__file__).resolve().parents[2]


def P(text): return {'kind': 'p', 'text': text}
def H(text, level=2): return {'kind': 'h', 'text': text, 'level': level}
def T(caption, headers, rows, widths=None): return {'kind': 'table', 'caption': caption, 'headers': headers, 'rows': rows, 'widths': widths}
def F(name, caption, width=165, height=190): return {'kind': 'figure', 'name': name, 'caption': caption, 'width': width, 'height': height}
def C(text): return {'kind': 'code', 'text': text}
def S(path): return C((ROOT/path).read_text())
def Page(title, *blocks, level=1, main=False): return {'title':title,'blocks':list(blocks),'level':level,'main':main}


def font(run, size=14, bold=False, name='Times New Roman'):
    run.font.name=name;run.font.size=Pt(size);run.font.bold=bold;run.font.color.rgb=RGBColor(0,0,0)
    run._element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'),name)


def field(paragraph, instruction, result='1'):
    node=OxmlElement('w:fldSimple');node.set(qn('w:instr'), instruction)
    r=OxmlElement('w:r');t=OxmlElement('w:t');t.text=str(result);r.append(t);node.append(r);paragraph._p.append(node)


def document():
    doc=Document();section=doc.sections[0]
    section.page_width=Mm(210);section.page_height=Mm(297)
    section.top_margin=Mm(20);section.bottom_margin=Mm(20)
    section.left_margin=Mm(30);section.right_margin=Mm(15)
    section.footer_distance=Mm(10);section.header_distance=Mm(10)
    section.different_first_page_header_footer=True
    normal=doc.styles['Normal'];normal.font.name='Times New Roman';normal.font.size=Pt(14)
    f=normal.paragraph_format;f.line_spacing=1.5;f.first_line_indent=Mm(12.5)
    f.space_after=Pt(0);f.space_before=Pt(0);f.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY
    f.widow_control=True
    for level in (1,2,3):
        style=doc.styles['Heading '+str(level)];style.font.name='Times New Roman';style.font.size=Pt(14);style.font.color.rgb=RGBColor(0,0,0);style.font.bold=True
        pf=style.paragraph_format;pf.first_line_indent=Mm(12.5);pf.line_spacing=1.5
        pf.space_before=Pt(9 if level>1 else 0);pf.space_after=Pt(6)
        pf.keep_with_next=True;pf.alignment=WD_ALIGN_PARAGRAPH.LEFT
    footer=section.footer.paragraphs[0];footer.alignment=WD_ALIGN_PARAGRAPH.CENTER
    footer.paragraph_format.first_line_indent=Mm(0);footer.paragraph_format.line_spacing=1
    field(footer,'PAGE')
    settings=doc.settings.element
    update=OxmlElement('w:updateFields');update.set(qn('w:val'),'true');settings.append(update)
    doc.core_properties.author='Салихов Руслан Р.'
    doc.core_properties.subject='Курсовая работа по дисциплине «Базы данных»'
    doc.core_properties.title='Информационная система управления продажами цифровых подарочных сертификатов'
    return doc


def paragraph(doc,text,size=14,style=None):
    p=doc.add_paragraph(style=style);font(p.add_run(text),size)
    return p


def heading(doc,text,level=1,bookmark=None):
    p=doc.add_paragraph(style='Heading '+str(level));font(p.add_run(text),14,True)
    if not re.match(r'^(\d|[А-Я]\.\d)',text):
        p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.first_line_indent=Mm(0)
    if bookmark:
        bid=str(bookmark[0]);name=bookmark[1]
        start=OxmlElement('w:bookmarkStart');start.set(qn('w:id'),bid);start.set(qn('w:name'),name)
        end=OxmlElement('w:bookmarkEnd');end.set(qn('w:id'),bid)
        p._p.insert(0,start);p._p.append(end)
    return p


def title_page(doc):
    parts=[
        ('ФЕДЕРАЛЬНОЕ ГОСУДАРСТВЕННОЕ АВТОНОМНОЕ\nОБРАЗОВАТЕЛЬНОЕ УЧРЕЖДЕНИЕ ВЫСШЕГО ОБРАЗОВАНИЯ\n«МОСКОВСКИЙ АВИАЦИОННЫЙ ИНСТИТУТ\n(НАЦИОНАЛЬНЫЙ ИССЛЕДОВАТЕЛЬСКИЙ УНИВЕРСИТЕТ)»',False,0),
        ('Институт № 8 «Компьютерные науки»\nОбразовательный центр Института № 8',False,0),
        ('КУРСОВАЯ РАБОТА',True,66),
        ('Пояснительная записка\nпо дисциплине «Базы данных»',False,0),
        ('Тема: «Информационная система управления продажами цифровых подарочных сертификатов»',True,8),
    ]
    for text,bold,before in parts:
        p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.first_line_indent=Mm(0)
        p.paragraph_format.space_before=Pt(before);font(p.add_run(text),14,bold)
    p=doc.add_paragraph();p.paragraph_format.space_before=Pt(48);p.paragraph_format.left_indent=Mm(85);p.paragraph_format.first_line_indent=Mm(0);p.alignment=WD_ALIGN_PARAGRAPH.LEFT
    font(p.add_run('Выполнил:\nстудент группы М8О-309БВ-24\nСалихов Руслан Р.\n\nПроверил:\nпреподаватель\nГрубенко М. Д.'),14)
    p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.first_line_indent=Mm(0);p.paragraph_format.space_before=Pt(62)
    font(p.add_run('Москва, 2026'),14)


def table(doc,block):
    cap=paragraph(doc,block['caption'],12);cap.paragraph_format.first_line_indent=Mm(0);cap.paragraph_format.line_spacing=1;cap.paragraph_format.space_before=Pt(6);cap.paragraph_format.space_after=Pt(5);cap.paragraph_format.keep_with_next=True;cap.alignment=WD_ALIGN_PARAGRAPH.LEFT
    data=[block['headers']]+block['rows'];t=doc.add_table(rows=0,cols=len(data[0]));t.style='Table Grid';t.autofit=False
    if block.get('widths'):
        for col,width in zip(t.columns,block['widths']):col.width=Mm(width)
    for i,row in enumerate(data):
        cells=t.add_row().cells
        if block.get('widths'):
            for cell,width in zip(cells,block['widths']):cell.width=Mm(width)
        trpr=cells[0]._tc.getparent().get_or_add_trPr()
        cant=OxmlElement('w:cantSplit');trpr.append(cant)
        if i==0:
            repeat=OxmlElement('w:tblHeader');trpr.append(repeat)
        for cell,value in zip(cells,row):
            p=cell.paragraphs[0];p.alignment=WD_ALIGN_PARAGRAPH.LEFT
            pf=p.paragraph_format;pf.first_line_indent=Mm(0);pf.line_spacing=1;pf.space_after=Pt(3);pf.space_before=Pt(3)
            font(p.add_run(str(value)),12,i==0)
            margins=OxmlElement('w:tcMar')
            for side in ['top','left','bottom','right']:
                el=OxmlElement('w:'+side);el.set(qn('w:w'),'65');el.set(qn('w:type'),'dxa');margins.append(el)
            cell._tc.get_or_add_tcPr().append(margins)
    return t


def figure(doc,block):
    import fitz
    path=ROOT/'docs'/block['name']
    if not path.exists():raise FileNotFoundError(path)
    if path.suffix=='.svg':
        # PNG строится из того же SVG кодом build.py.
        path=path.with_suffix('.png')
    from PIL import Image
    with Image.open(path) as img:w,h=img.size
    width=min(block['width'],block['height']*w/h)
    p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.first_line_indent=Mm(0);p.paragraph_format.line_spacing=1;p.paragraph_format.keep_with_next=True
    p.add_run().add_picture(str(path),width=Mm(width))
    cap=paragraph(doc,block['caption'],12);cap.alignment=WD_ALIGN_PARAGRAPH.CENTER;cap.paragraph_format.first_line_indent=Mm(0);cap.paragraph_format.line_spacing=1;cap.paragraph_format.space_before=Pt(6);cap.paragraph_format.space_after=Pt(6)


def code(doc,text):
    for line in text.rstrip().splitlines():
        p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.LEFT;pf=p.paragraph_format;pf.first_line_indent=Mm(0);pf.line_spacing=1;pf.space_after=Pt(0);pf.space_before=Pt(0)
        font(p.add_run(line or ' '),12,False,'Courier New')


def render_block(doc,block):
    kind=block['kind']
    if kind=='p':paragraph(doc,block['text'],block.get('size',14))
    elif kind=='h':heading(doc,block['text'],block['level'])
    elif kind=='table':table(doc,block)
    elif kind=='figure':figure(doc,block)
    elif kind=='code':code(doc,block['text'])


def new_page(doc):
    p=doc.add_paragraph();p.paragraph_format.line_spacing=1;p.paragraph_format.space_after=Pt(0);p.paragraph_format.space_before=Pt(0)
    p.add_run().add_break(WD_BREAK.PAGE)
    p.paragraph_format.keep_with_next=True
    font(p.runs[0],1)


def toc_page(doc,entries,pages):
    heading(doc,'СОДЕРЖАНИЕ',1)
    for index,(text,level,bookmark) in enumerate(entries):
        p=doc.add_paragraph();pf=p.paragraph_format
        pf.first_line_indent=Mm(0);pf.left_indent=Mm(4 if level==2 else 0);pf.line_spacing=1.05;pf.space_after=Pt(2)
        pf.tab_stops.add_tab_stop(Mm(164-(4 if level==2 else 0)),WD_TAB_ALIGNMENT.RIGHT,WD_TAB_LEADER.DOTS)
        link=OxmlElement('w:hyperlink');link.set(qn('w:anchor'),bookmark)
        run=OxmlElement('w:r');pr=OxmlElement('w:rPr');sz=OxmlElement('w:sz');sz.set(qn('w:val'),'24');pr.append(sz);run.append(pr)
        t=OxmlElement('w:t');t.text=text;run.append(t);link.append(run);p._p.append(link)
        font(p.add_run('\t'),12)
        field(p,'PAGEREF '+bookmark+' \\h',pages.get(text,0))


def build(pages,output,page_numbers=None,front=True,page_count=None):
    doc=document();numbering=page_numbers or {}
    title_page(doc)
    page_list=list(pages)
    entries=[];bookmarks={};n=1
    for page in page_list:
        if page.get('toc',True):
            name=f'section_{n}';bookmarks[page['title']]=(n,name);entries.append((page['title'],page['level'],name));n+=1
        for block in page['blocks']:
            if block['kind']=='h' and block['level']==2:
                name=f'section_{n}';bookmarks[block['text']]=(n,name);entries.append((block['text'],2,name));n+=1
    # Реферат перед содержанием; два листа содержания не забирают основной текст.
    first=page_list.pop(0)
    h=heading(doc,first['title'],bookmark=bookmarks.get(first['title']))
    h.paragraph_format.page_break_before=True
    for b in first['blocks']:
        block=dict(b)
        if block['kind']=='p':block['text']=block['text'].replace('{PAGE_COUNT}',str(page_count or '—'))
        render_block(doc,block)
    midpoint=(len(entries)+1)//2
    for subset in [entries[:midpoint],entries[midpoint:]]:
        if subset:
            start=len(doc.paragraphs)
            toc_page(doc,subset,numbering)
            doc.paragraphs[start].paragraph_format.page_break_before=True
    for page in page_list:
        h=heading(doc,page['title'],page['level'],bookmarks.get(page['title']))
        h.paragraph_format.page_break_before=True
        for block in page['blocks']:
            if block['kind']=='h':heading(doc,block['text'],block['level'],bookmarks.get(block['text']))
            else:render_block(doc,block)
    output.parent.mkdir(parents=True,exist_ok=True);doc.save(output)
    return entries
