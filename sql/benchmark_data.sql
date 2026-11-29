-- Изолированная БД. Таблица fixture уже содержит одну строку на заказ.
INSERT INTO services (id, name) VALUES (1, 'Бумага'), (2, 'Экран'), (3, 'Поездка');
INSERT INTO products (id, service_id, nominal, price)
SELECT i, i, i * 1000, i * 950 FROM generate_series(1, 3) i;
INSERT INTO batches (id, product_id, label, received_at)
SELECT id, id, 'Измерительная партия', (SELECT min(created) FROM fixture)
FROM products;

INSERT INTO customers (id, name, email, password_hash)
SELECT DISTINCT customer_id, 'Покупатель ' || customer_id,
       'measure-' || customer_id || '@example.test', '!'
FROM fixture;

INSERT INTO codes (id, batch_id, token)
SELECT id, product_id, 'BENCH-' || id FROM fixture;

INSERT INTO orders (id, customer_id, created_at, expires_at)
SELECT id, customer_id, created, created + interval '30 minutes'
FROM fixture ORDER BY id;

INSERT INTO items (id, order_id, product_id, unit_price)
SELECT f.id, f.id, p.id, p.price
FROM fixture f JOIN products p ON p.id = f.product_id;

INSERT INTO reservations (id, item_id, code_id)
SELECT id, id, id FROM fixture;

INSERT INTO payments (order_id, amount, paid_at)
SELECT f.id, i.unit_price, f.created + interval '3 minutes'
FROM fixture f JOIN items i ON i.id = f.id
WHERE f.final_state = 'paid';

INSERT INTO issues (reservation_id, issued_at)
SELECT order_id, paid_at FROM payments;

UPDATE reservations r
SET released_at = f.created + CASE WHEN f.final_state = 'expired'
                               THEN interval '30 minutes' ELSE interval '6 minutes' END
FROM fixture f
WHERE f.id = r.id AND f.final_state IN ('expired', 'cancelled');

UPDATE orders o SET status = f.final_state
FROM fixture f
WHERE f.id = o.id AND f.final_state <> 'pending';
