"""Браузерные сценарии и снимки интерфейса в отдельной временной БД.

Нужны работающий Compose, собранный образ, requirements-docs.txt и Google Chrome.
Рабочая база магазина не изменяется. Порт 8011 занят только на время проверки.
"""
import argparse
import json
from pathlib import Path
import subprocess
import time
from urllib.request import urlopen
from uuid import uuid4

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def docker(*args):
    return subprocess.run(['docker', 'compose', *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8011)
    parser.add_argument('--output', type=Path, default=ROOT/'docs/screenshots')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    env = dict(line.split('=', 1) for line in (ROOT/'.env').read_text().splitlines() if '=' in line)
    dbname = 'fikus_browser_' + uuid4().hex[:12]
    container = None
    base = f'http://127.0.0.1:{args.port}'
    checks = []
    console_errors = []
    docker('run', '--rm', '-T', 'init', 'python', '-c',
           f"from scripts.manage import connect_owner; c=connect_owner('postgres'); c.autocommit=True; c.execute('CREATE DATABASE {dbname}'); c.close()")
    try:
        docker('run', '--rm', '-T', '-e', f'PGDATABASE={dbname}', 'init', 'python', '-m', 'scripts.manage', 'init')
        container = docker('run', '-d', '--no-deps', '-e', f'PGDATABASE={dbname}', '-p', f'127.0.0.1:{args.port}:8000', 'web')
        for attempt in range(60):
            try:
                with urlopen(base+'/shop', timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(.25)
        else:
            raise RuntimeError('Временный веб-сервер не запустился')
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chrome', headless=True)
            contexts = {role: browser.new_context(viewport={'width':1440,'height':1100}, device_scale_factor=2) for role in ('admin','buyer','guest','stranger')}
            pages = {role: context.new_page() for role,context in contexts.items()}
            for page in pages.values():
                page.on('pageerror', lambda error: console_errors.append(str(error)))
            for role in ('admin','buyer'):
                page = pages[role]
                page.goto(base+'/login')
                page.get_by_label('Электронная почта',exact=True).fill(role+'@fikus.test')
                page.get_by_label('Пароль',exact=True).fill(env[role.upper()+'_PASSWORD'])
                page.get_by_role('button',name='Войти',exact=True).click()
                page.wait_for_load_state('networkidle')
                if '/login' in page.url:
                    raise RuntimeError('Вход не выполнен: '+role)

            def capture(page,name,selector='main',height=570):
                page.evaluate('document.fonts.ready')
                page.locator('.app-frame').screenshot(path=str(args.output/(name+'.png')))
                bounds=page.locator(selector).bounding_box()
                frame=page.locator('.app-frame').bounding_box()
                bounds['height']=min(bounds['height'],height,frame['y']+frame['height']-90-bounds['y'])
                if bounds['height']>0:
                    page.screenshot(path=str(args.output/('print-'+name+'.png')),clip=bounds)

            guest, admin, buyer = (pages[k] for k in ('guest','admin','buyer'))
            guest.goto(base+'/shop'); guest.wait_for_load_state('networkidle')
            capture(guest,'shop')
            # Фрагмент от заголовка каталога: первый ряд карточек целиком и читаемый шрифт.
            heading=guest.locator('.catalog-heading').bounding_box()
            heading['height']=520
            guest.screenshot(path=str(args.output/'print-shop.png'),clip=heading)
            guest.get_by_role('button',name='Добавить в корзину: Apple Gift Card · 10 USD',exact=True).click()
            guest.goto(base+'/cart'); guest.wait_for_load_state('networkidle'); capture(guest,'cart',height=650)
            guest.get_by_role('button',name='Оформить заказ',exact=True).click();guest.wait_for_load_state('networkidle')
            order_path=guest.url.removeprefix(base)
            if not order_path.startswith('/orders/') or guest.locator('.issued-code').count():
                raise RuntimeError('Некорректное создание гостевого заказа')
            capture(guest,'order-pending',height=650)
            if pages['stranger'].goto(base+order_path).status != 404:
                raise RuntimeError('Чужому посетителю раскрыт заказ')
            guest.get_by_role('button',name='Я оплатил',exact=True).click();guest.wait_for_load_state('networkidle')
            admin.goto(base+'/admin'+order_path)
            admin.get_by_label('Фактически получено, ₽').fill('1290')
            capture(admin,'payment-review',height=650)
            admin.get_by_role('button',name='Подтвердить оплату и выдать коды',exact=True).click();admin.wait_for_load_state('networkidle')
            guest.reload();guest.wait_for_load_state('networkidle')
            if guest.locator('.issued-code').count()!=1:
                raise RuntimeError('Гость не получил оплаченный код')
            capture(guest,'order-paid',height=570)
            admin.goto(base+'/admin'); capture(admin,'admin-payments')
            admin.goto(base+'/admin/catalog'); capture(admin,'admin-catalog')
            admin.goto(base+'/admin/inventory'); capture(admin,'admin-inventory',height=630)
            admin.goto(base+'/admin/cards'); capture(admin,'admin-cards',height=630)
            # Пополнение и покупка с баланса также проходят через настоящие формы.
            buyer.goto(base+'/balance')
            buyer.get_by_label('Сумма пополнения, ₽').fill('900')
            buyer.get_by_role('button',name='Получить реквизиты',exact=True).click();buyer.wait_for_load_state('networkidle')
            topup_path=buyer.url.removeprefix(base)
            buyer.get_by_role('button',name='Я оплатил',exact=True).click();buyer.wait_for_load_state('networkidle')
            admin.goto(base+'/admin'+topup_path)
            admin.get_by_label('Фактически получено, ₽').fill('900')
            admin.get_by_role('button',name='Подтвердить и зачислить',exact=True).click();admin.wait_for_load_state('networkidle')
            buyer.goto(base+'/balance'); capture(buyer,'balance',height=640)
            buyer.goto(base+'/shop')
            buyer.get_by_role('button',name='Добавить в корзину: Xbox Gift Card · 100 TRY',exact=True).click()
            buyer.goto(base+'/cart')
            buyer.locator('input[name=method][value=wallet]').check()
            buyer.get_by_role('button',name='Оформить заказ',exact=True).click();buyer.wait_for_load_state('networkidle')
            wallet_order=buyer.url.removeprefix(base)
            if buyer.locator('.issued-code').count()!=1:
                raise RuntimeError('Оплата с баланса не выдала код')
            admin.goto(base+'/admin/reports?report=dynamics')
            admin.get_by_role('button',name='Обновить сводку',exact=True).click();admin.wait_for_load_state('networkidle')
            capture(admin,'reports',height=630)
            urls={
              'admin':['/admin','/admin/catalog','/admin/inventory','/admin/cards','/admin/orders','/admin/topups','/admin/reports?report=ranking','/admin/audit'],
              'buyer':['/shop','/cart','/orders','/balance',wallet_order],
              'guest':['/shop','/cart','/orders',order_path],
            }
            for role,paths in urls.items():
                page=pages[role]
                for width in (1440,390,320):
                    page.set_viewport_size({'width':width,'height':1100 if width==1440 else 844})
                    for path in paths:
                        response=page.goto(base+path);page.wait_for_load_state('networkidle')
                        overflow=page.evaluate('document.documentElement.scrollWidth>innerWidth || document.querySelector(".app-scroll").scrollWidth>document.querySelector(".app-scroll").clientWidth+1')
                        record={'role':role,'path':path,'width':width,'status':response.status,'overflow':overflow}
                        checks.append(record)
                        if response.status!=200 or overflow:
                            raise RuntimeError(str(record))
                    if width==390:
                        page.goto(base+('/admin' if role=='admin' else '/shop'))
                        page.screenshot(path=str(args.output/(role+'-mobile.png')))
            if console_errors:
                raise RuntimeError(str(console_errors))
            browser.close()
        report={'pages':checks,'console_errors':console_errors,'guest_issuance':True,'wallet_issuance':True,'foreign_order_status':404,'isolated_database':True}
        (args.output/'checks.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
        print(f'Браузер: {len(checks)} страниц, все HTTP 200, без горизонтального переполнения. Гостевая выдача и баланс проверены.')
    finally:
        if container:
            subprocess.run(['docker','rm','-f',container],capture_output=True,check=True)
        docker('run','--rm','-T','init','python','-c',f"from scripts.manage import connect_owner; c=connect_owner('postgres'); c.autocommit=True; c.execute('DROP DATABASE {dbname} WITH (FORCE)'); c.close()")


if __name__=='__main__':
    main()
