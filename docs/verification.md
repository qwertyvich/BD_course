# Протокол проверки

Стенд: PostgreSQL 17.12 (Alpine, x86-64), Python 3.12, Docker Compose. Запуск из корня проекта:

```sh
docker compose up --build -d
docker compose run --rm init python -m unittest discover -s tests -v
```

Сценарий создаёт отдельную БД для каждого теста. Покупатель и администратор проходят через обычные HTML-формы FastAPI, бизнес-функции вызываются под прикладной ролью. Подключение владельца создаёт стенд, имитирует промежуточный отказ и проверяет внутреннее состояние.

| Проверяемое свойство | Условие опыта | Наблюдение |
| --- | --- | --- |
| Миграция и наполнение | Старая строка без срока, два применения миграций. Отдельно — два запуска seed | Ключ прежний, срок рассчитан, данные сохраняются без дублирования |
| CRUD и права | Создание, чтение, правка и удаление справочников, попытка чтения токенов и прямой записи | Разрешённые действия выполнены, лишние права отклонены |
| Приёмка CSV | Верная партия, повтор внутри файла, конфликт с базой, неверный формат | Только целиком корректная партия принята |
| Откат брони | Первая позиция доступна, для второй кода нет | Откатились заказ, позиции, резервы и аудит |
| Откат оплаты | После INSERT платежа тестовый триггер прерывает создание выдачи | Платёж и его аудит исчезли, статус pending. После снятия тестового триггера заказ оплачен успешно |
| Конкуренция | Последний код, два независимых соединения, оба порядка прихода, затем ROLLBACK первого | Ожидание подтверждено pg_blocking_pids. После COMMIT покупает первый, после ROLLBACK покупает второй |
| Отмена и срок | Отмена, повторный резерв, истечение, повторная обработка | История сохраняется, свободный остаток восстанавливается один раз, оплата за пределами срока отклонена |
| Владение | Два покупателя смотрят один заказ, администратор подтверждает сумму | Выданные коды доступны владельцу, чужая карточка даёт HTTP 404 |
| Корректность аналитики | Три номинала, две покупки Анны суммарно на 400 ₽, Борис без заказов | Доли лидеров по 50 %, ранг у обоих 1. Нулевой остаток виден. У Анны две покупки. После REFRESH дневной оборот 400 ₽ |
| HTTP-формы | Регистрация, вход и выход, проверка CSRF, роли, фильтр, пагинация, ошибка и повтор оплаты | Маршруты вернули ожидаемые статусы, некорректная партия и неполная оплата не создают частичных данных |

Дополнительно проверено обращение по HTTP к запущенному контейнеру с отдельными cookie-сессиями. Под администратором открыты обзор, каталог, склад, аудит, заказы, карточка и все семь вариантов страницы отчётов. Под покупателем — витрина и личные заказы. Визуальные снимки браузера в этот протокол не включены.

Для диаграммы склада проверены два состояния товара. После резерва отображается один свободный и один зарезервированный код. После подтверждения отображается один свободный и один выданный код.

## Фактический вывод unittest

```text
test_catalog_crud_filters_and_pagination (test_http.WebTests.test_catalog_crud_filters_and_pagination) ... ok
test_login_logout_and_missing_form_token (test_http.WebTests.test_login_logout_and_missing_form_token) ... ok
test_sale_through_two_accounts_and_reports (test_http.WebTests.test_sale_through_two_accounts_and_reports) ... ok
test_last_code_buyer_a_first (test_model.ConcurrencyTests.test_last_code_buyer_a_first) ... ok
test_last_code_buyer_b_first (test_model.ConcurrencyTests.test_last_code_buyer_b_first) ... ok
test_last_code_first_rolls_back (test_model.ConcurrencyTests.test_last_code_first_rolls_back) ... ok
test_demo_seed_is_repeatable_and_has_four_order_states (test_model.MigrationTest.test_demo_seed_is_repeatable_and_has_four_order_states) ... ok
test_existing_order_survives_deadline_migration_and_second_run (test_model.MigrationTest.test_existing_order_survives_deadline_migration_and_second_run) ... ok
test_analytical_reports_on_known_fixture (test_model.ModelTests.test_analytical_reports_on_known_fixture) ... ok
test_cancellation_and_expiry_preserve_history_and_release_stock (test_model.ModelTests.test_cancellation_and_expiry_preserve_history_and_release_stock) ... ok
test_catalog_crud_and_restricted_role (test_model.ModelTests.test_catalog_crud_and_restricted_role) ... ok
test_import_is_atomic_for_duplicate_or_bad_format (test_model.ModelTests.test_import_is_atomic_for_duplicate_or_bad_format) ... ok
test_issuance_failure_after_payment_rolls_back_payment_and_audit (test_model.ModelTests.test_issuance_failure_after_payment_rolls_back_payment_and_audit) ... ok
test_paid_order_snapshot_visibility_and_audit (test_model.ModelTests.test_paid_order_snapshot_visibility_and_audit) ... ok
test_shortage_after_first_line_rolls_back_every_write (test_model.ModelTests.test_shortage_after_first_line_rolls_back_every_write) ... ok
test_trigger_rejects_issued_release_and_mismatched_code (test_model.ModelTests.test_trigger_rejects_issued_release_and_mismatched_code) ... ok

----------------------------------------------------------------------
Ran 16 tests in 6.949s

OK
```
