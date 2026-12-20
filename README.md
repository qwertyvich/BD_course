# ИС управления продажами цифровых подарочных сертификатов

Курсовая работа по дисциплине «Базы данных». Тема: «Информационная система управления продажами цифровых подарочных сертификатов».

Выполнил: Салихов Руслан Р., группа М8О-309БВ-24. Преподаватель: Грубенко М. Д.

Индивидуальный вклад автора — выбор и согласование темы, постановка требований к системе и проверка пользовательских сценариев.

Система ведёт каталог, партии кодов, заказы, резервы, оплаты и выдачи. Предусмотрены гостевые покупки, регистрация, ручное подтверждение переводов и баланс магазина. База данных — PostgreSQL; приложение — FastAPI, Jinja2 и psycopg.

## Запуск

Нужны Git, Python 3 и работающий Docker Desktop. Зависимости приложения устанавливаются в контейнере.

```sh
git clone https://github.com/qwertyvich/BD_course.git
cd BD_course
python3 scripts/setup.py
docker compose up --build -d
docker compose ps -a
```

Сайт: **http://localhost:8010**. Описание HTTP-форм: **http://localhost:8010/docs**.

Состояние готовой установки: `db` — healthy, `init` — Exited (0), `web` и `expiry` работают. `init` применяет миграции и первоначальное наполнение, затем завершает работу.

| Роль | Почта | Пароль |
| --- | --- | --- |
| Администратор | admin@fikus.test | ADMIN_PASSWORD в локальном .env |
| Покупатель | buyer@fikus.test | BUYER_PASSWORD в локальном .env |

`setup.py` создаёт случайные пароли и ключ сессии один раз. Файл `.env` исключён из Git и Docker-образа. Начальные коды и банковские реквизиты предназначены для демонстрации. Если порт занят, задайте другой `PORT` в `.env` и повторите запуск.

## Материалы работы

- [Пояснительная записка, PDF](docs/note.pdf) и [DOCX](docs/note.docx).
- [Полная ER-диаграмма](docs/figures/er.svg). Печатные листы: [каталог и склад](docs/figures/er-catalog.svg), [заказы и выдача](docs/figures/er-sales.svg), [переводы и баланс](docs/figures/er-finance.svg).
- [Результаты испытаний](docs/testing/README.md).
- [Исследование производительности](docs/performance/README.md) и [планы выполнения](docs/performance/results.json).

В `app` находятся обработчики и шаблоны, в `sql/migrations` — схема и бизнес-функции, в `sql/queries` — девять запросов чтения. `sql/demo.sql` содержит первоначальные данные; `tests` — автоматизированные проверки.

## Проверки

```sh
# Интеграционные проверки в отдельных временных базах
docker compose run --rm init python -m unittest discover -s tests -v

# Конкурентный доступ к последнему коду
docker compose run --rm init python -m unittest discover -s tests -k ConcurrencyTests -v

# Сравнение трёх запросов до и после индексации на 100000 заказов
docker compose run --rm init python -m scripts.benchmark --rows 100000
```

Тесты и исследование создают отдельные базы и удаляют их после завершения. Приложение использует роль `store_app`; её права заданы в `sql/privileges.sql`.

## Остановка и диагностика

```sh
docker compose logs --tail=40 init web expiry
docker compose down
docker compose up -d
```

Обычный `down` сохраняет данные в томе. Флаг `--volumes` удаляет том. Существующий `.env` нужен для повторного подключения к установленной БД.
