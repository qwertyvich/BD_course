-- Детерминированное распределение; календарь отсчитывается от дня запуска (МСК).
SELECT set_config('store.actor','demo',true);
INSERT INTO customers(name,email,password_hash)
SELECT names[(n-1)%cardinality(names)+1], 'client'||n||'@example.test','disabled'
FROM generate_series(1,38)n CROSS JOIN (VALUES (ARRAY[
 'Ирина Соколова','Алексей Ким','Полина Орлова','Михаил Волков','Елена Смирнова','Павел Левин',
 'Ольга Романова','Роман Лавров','Вера Игнатова','Даниил Зайцев','Алиса Белова','Лев Панин',
 'Софья Королёва','Марк Серов','Антон Исаев','Мария Петрова','Иван Крылов','Инна Павлова',
 'Арсений Литвинов','Юлия Мельник','Никита Семёнов','Дарья Морозова','Ян Власов','Лидия Осипова',
 'Тимур Нуриев','Ксения Соловьёва','Фёдор Дроздов','Ева Калинина','Глеб Ершов','Людмила Фомина',
 'Артём Макаров','Таисия Белова','Леонид Громов','Валерия Сафонова','Пётр Филатов',
 'Майя Горина','Борис Гусев','Нина Зотова'])) AS people(names);
INSERT INTO services(name) VALUES ('Apple'),('PlayStation'),('Xbox'),('Steam'),('Roblox'),('Netflix');
INSERT INTO products(service_id,nominal,price,title,region,currency,description)
SELECT s.id,d.nominal,d.price,s.name||' Gift Card · '||d.nominal::text||' '||d.currency,
 d.region,d.currency,'Демонстрационный сертификат. Проверьте регион аккаунта перед активацией. Коды учебные, без реальной стоимости.'
FROM services s JOIN (VALUES
 ('Apple',10,1290,'USD','США'),('Apple',25,2990,'USD','США'),
 ('PlayStation',1000,1190,'INR','Индия'),('PlayStation',2000,2290,'INR','Индия'),
 ('Xbox',100,349,'TRY','Турция'),('Xbox',300,949,'TRY','Турция'),
 ('Steam',1000,1190,'RUB','Россия'),('Steam',3000,3390,'RUB','Россия'),
 ('Roblox',10,1490,'USD','США'),('Roblox',25,3490,'USD','США'),
 ('Netflix',100,399,'TRY','Турция'),('Netflix',250,999,'TRY','Турция')
) AS d(brand,nominal,price,currency,region) ON d.brand=s.name ORDER BY s.id,d.nominal;
INSERT INTO payment_cards(label,bank,recipient,number)
VALUES('Учебные реквизиты. Реальные переводы не выполняются.','Демо-банк','Учебный магазин','0000000000000000');
INSERT INTO batches(product_id,label,received_at)
SELECT id,'Стартовая поставка',current_date-40 FROM products;
INSERT INTO codes(batch_id,token)
SELECT b.id,'DEMO-'||lpad(b.id::text,2,'0')||'-'||lpad(n::text,5,'0')
FROM batches b CROSS JOIN LATERAL generate_series(1, CASE WHEN b.id=12 THEN 0 WHEN b.id IN (2,5) THEN 26 ELSE 110 END)n;
INSERT INTO orders(customer_id,status,created_at,expires_at,card_id)
SELECT CASE WHEN n%9=0 THEN 2 ELSE 3+(n%35) END,'pending',t,t+interval '30 minutes',1
FROM generate_series(1,278)n CROSS JOIN LATERAL (SELECT
CASE WHEN n>272 THEN now()-interval '15 seconds'*(278-n)
ELSE (current_date - ((273-n)/10+1))::timestamptz + interval '9 hours' + interval '23 minutes'*(n%10) END AS t) d;
INSERT INTO items(order_id,product_id,unit_price)
SELECT o.id,p.id,p.price FROM orders o JOIN products p ON p.id=1+o.id%11 ORDER BY o.id;
INSERT INTO reservations(item_id,code_id)
SELECT i.id,c.id FROM
(SELECT i.*,row_number() OVER(PARTITION BY i.product_id ORDER BY i.id) seq FROM items i)i
JOIN (SELECT c.id,b.product_id,row_number() OVER(PARTITION BY b.product_id ORDER BY c.id) seq
FROM codes c JOIN batches b ON b.id=c.batch_id)c USING(product_id,seq);
UPDATE reservations r SET released_at=CASE WHEN o.id%2=0 THEN o.created_at+interval '10 minutes' ELSE o.expires_at END FROM items i JOIN orders o ON o.id=i.order_id
WHERE r.item_id=i.id AND o.id<=272 AND o.id%7=0;
UPDATE orders SET status=CASE WHEN id%2=0 THEN 'cancelled' ELSE 'expired' END WHERE id<=272 AND id%7=0;
INSERT INTO payments(order_id,amount,paid_at)
SELECT o.id,sum(i.unit_price),o.created_at+interval '4 minutes'+interval '1 minute'*(o.id%9)
FROM orders o JOIN items i ON i.order_id=o.id WHERE o.status='pending' AND o.id<=272 GROUP BY o.id;
INSERT INTO issues(reservation_id,issued_at) SELECT r.id,p.paid_at FROM reservations r JOIN items i ON i.id=r.item_id JOIN payments p ON p.order_id=i.order_id;
UPDATE orders o SET status='paid' FROM payments p WHERE p.order_id=o.id;
-- После исторических продаж для одного номинала введена новая розничная цена.
UPDATE products SET price=price-50 WHERE id=3;
SELECT confirm_topup(create_topup(2,1500),1500);
SELECT create_topup(2,750);
SELECT refresh_sales();
