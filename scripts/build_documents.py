"""Собрать DOCX и, при наличии LibreOffice, PDF с проверкой пагинации.

python -m scripts.build_documents --soffice /Applications/LibreOffice.app/Contents/MacOS/soffice
Генератор не нужен для запуска самой информационной системы.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import sys

from docs.source.layout import ROOT, build
from docs.source.note_content import make_pages


def normalize(text):
    return re.sub(r'\s+', ' ', text).strip()


def convert(soffice, source, target, profile):
    command=[soffice, '-env:UserInstallation='+profile.as_uri(), '--headless',
             '--convert-to', 'pdf:writer_pdf_Export', '--outdir', str(target), str(source)]
    result=subprocess.run(command,check=True,capture_output=True,text=True,timeout=90)
    pdf=target/(source.stem+'.pdf')
    if not pdf.exists():raise RuntimeError('PDF не создан: '+result.stdout+result.stderr)
    return pdf


def inspect(pdf,pages):
    import fitz
    d=fitz.open(pdf);numbers={};problems=[];texts=[]
    for index,page in enumerate(d):
        # Сначала верхние блоки: номер в нижнем колонтитуле не мешает поиску.
        blocks=sorted(page.get_text('blocks'),key=lambda b:(round(b[1]/10),b[0]))
        body=normalize(' '.join(b[4] for b in blocks if b[1]<730))
        texts.append(body)
        for b in blocks:
            if b[1]<40 or (b[3]>793 and not b[1]>790):
                problems.append({'page':index+1,'type':'out_of_body','text':b[4][:100]})
    for page in pages:
        title=normalize(page['title'])
        for i,body in enumerate(texts):
            if (i==1 or i>=4) and body.startswith(title):
                numbers[page['title']]=i+1;break
        for b in page['blocks']:
            if b['kind']=='h':
                for i,body in enumerate(texts):
                    if i>=4 and normalize(b['text']) in body:
                        numbers[b['text']]=i+1;break
    missing=[p['title'] for p in pages if p['title'] not in numbers]
    main_start=numbers.get('ВВЕДЕНИЕ',0);main_end=numbers.get('СПИСОК ИСПОЛЬЗОВАННЫХ ИСТОЧНИКОВ',0)-1
    return {'pages':len(d),'main_start':main_start,'main_end':main_end,'main_pages':main_end-main_start+1,
            'page_numbers':numbers,'missing_headings':missing,'layout_issues':problems,
            'figures':sum(1 for p in pages for b in p['blocks'] if b['kind']=='figure'),
            'tables':sum(1 for p in pages for b in p['blocks'] if b['kind']=='table'),
            'appendices':sum(p['title'].startswith('ПРИЛОЖЕНИЕ') for p in pages)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--soffice',default=os.environ.get('SOFFICE_PATH') or shutil.which('soffice'))
    parser.add_argument('--docx-only',action='store_true')
    args=parser.parse_args()
    pages=make_pages();source=ROOT/'docs/note.docx';report_path=ROOT/'docs/document-validation.json'
    build(pages,source)
    if args.docx_only:print(source);return
    if not args.soffice:
        candidate=Path('/Applications/LibreOffice.app/Contents/MacOS/soffice')
        if candidate.exists():args.soffice=str(candidate)
        else:parser.error('DOCX создан. Для PDF задайте --soffice или используйте --docx-only.')
    # Рендер вне репозитория: профиль и временные результаты не публикуются.
    with tempfile.TemporaryDirectory(prefix='tirazh-docs-') as tmp:
        tmp=Path(tmp);profile=tmp/'profile'
        pdf=convert(args.soffice,source,tmp,profile)
        first=inspect(pdf,pages)
        if first['missing_headings']:print('Не найдены заголовки:',first['missing_headings'])
        # Подстановка чисел и связей в содержание; текст не меняет набор страниц.
        build(pages,source,first['page_numbers'],page_count=first['pages'])
        pdf.unlink();pdf=convert(args.soffice,source,tmp,profile)
        final=inspect(pdf,pages)
        shutil.copy2(pdf,ROOT/'docs/note.pdf')
    final['source']='docs/source/note_content.py';final['renderer']='LibreOffice'
    report_path.write_text(json.dumps(final,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in final.items() if k!='page_numbers'},ensure_ascii=False,indent=2))
    if final['main_pages']>20 or final['missing_headings']:
        sys.exit('Записка требует исправления пагинации: основной текст ≤20 страниц.')


if __name__=='__main__':main()
