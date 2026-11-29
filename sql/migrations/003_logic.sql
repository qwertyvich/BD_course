CREATE FUNCTION guard_reservation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP='UPDATE' THEN
    IF OLD.released_at IS NOT NULL OR NEW.item_id<>OLD.item_id OR NEW.code_id<>OLD.code_id
       OR EXISTS (SELECT 1 FROM issues WHERE reservation_id=OLD.id) THEN
      RAISE EXCEPTION 'Изменение закрытого или выданного резерва запрещено';
    END IF;
  ELSE
    IF NOT EXISTS (
      SELECT 1 FROM items i JOIN orders o ON o.id=i.order_id
      JOIN codes c ON c.id=NEW.code_id JOIN batches b ON b.id=c.batch_id
      WHERE i.id=NEW.item_id AND i.product_id=b.product_id AND o.status='pending'
    ) THEN RAISE EXCEPTION 'Код не соответствует позиции открытого заказа'; END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER reservation_check BEFORE INSERT OR UPDATE ON reservations
FOR EACH ROW EXECUTE FUNCTION guard_reservation();

CREATE FUNCTION guard_payment() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE o orders;
BEGIN
  SELECT * INTO o FROM orders WHERE id=NEW.order_id FOR UPDATE;
  IF o.status IS DISTINCT FROM 'pending' OR o.expires_at<=NEW.paid_at
     OR NEW.paid_at<o.created_at OR NEW.amount IS DISTINCT FROM
       (SELECT sum(unit_price) FROM items WHERE order_id=o.id) THEN
    RAISE EXCEPTION 'Для выдачи нужна полная оплата действующего заказа';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER payment_check BEFORE INSERT ON payments FOR EACH ROW EXECUTE FUNCTION guard_payment();

CREATE FUNCTION guard_issue() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM reservations r JOIN items i ON i.id=r.item_id
    JOIN payments p ON p.order_id=i.order_id WHERE r.id=NEW.reservation_id
    AND r.released_at IS NULL AND p.paid_at<=NEW.issued_at) THEN
      RAISE EXCEPTION 'Выдача возможна только по оплаченному резерву'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER issue_check BEFORE INSERT ON issues FOR EACH ROW EXECUTE FUNCTION guard_issue();

CREATE FUNCTION guard_order() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF OLD.status<>'pending' OR NEW.status='pending' THEN RAISE EXCEPTION 'Заказ уже закрыт'; END IF;
 IF NEW.status='paid' THEN
   IF NOT EXISTS(SELECT FROM payments WHERE order_id=NEW.id) OR EXISTS(
     SELECT FROM items i LEFT JOIN reservations r ON r.item_id=i.id
     LEFT JOIN issues x ON x.reservation_id=r.id WHERE i.order_id=NEW.id AND x.reservation_id IS NULL
   ) THEN RAISE EXCEPTION 'Не все позиции выданы'; END IF;
 ELSIF EXISTS(SELECT FROM reservations r JOIN items i ON i.id=r.item_id
              WHERE i.order_id=NEW.id AND r.released_at IS NULL)
       OR EXISTS(SELECT FROM payments WHERE order_id=NEW.id) THEN
   RAISE EXCEPTION 'Сначала освободите неоплаченные резервы';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER order_transition BEFORE UPDATE OF status ON orders FOR EACH ROW EXECUTE FUNCTION guard_order();

CREATE FUNCTION write_audit() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE before_row jsonb:=to_jsonb(OLD); after_row jsonb:=to_jsonb(NEW);
BEGIN
 INSERT INTO audit_log(entity,entity_id,action,actor,old_data,new_data)
 VALUES(TG_TABLE_NAME,coalesce(after_row->>TG_ARGV[0],before_row->>TG_ARGV[0])::bigint,TG_OP,
        coalesce(nullif(current_setting('store.actor',true),''),session_user),before_row,after_row);
 RETURN NULL;
END $$;
CREATE TRIGGER order_audit AFTER INSERT OR UPDATE OR DELETE ON orders FOR EACH ROW EXECUTE FUNCTION write_audit('id');
CREATE TRIGGER payment_audit AFTER INSERT OR UPDATE OR DELETE ON payments FOR EACH ROW EXECUTE FUNCTION write_audit('order_id');

CREATE VIEW v_stock AS
SELECT p.id,p.service_id,s.name,p.nominal,p.price,p.active,
 count(c.id) FILTER (WHERE r.id IS NULL) AS available,
 count(r.id) FILTER (WHERE x.reservation_id IS NULL) AS reserved,
 count(x.reservation_id) AS sold
FROM products p JOIN services s ON s.id=p.service_id LEFT JOIN batches b ON b.product_id=p.id
LEFT JOIN codes c ON c.batch_id=b.id LEFT JOIN reservations r ON r.code_id=c.id AND r.released_at IS NULL
LEFT JOIN issues x ON x.reservation_id=r.id GROUP BY p.id,s.name;

CREATE VIEW v_orders AS
SELECT o.*, c.name AS customer,c.email,coalesce(t.total,0) AS total,coalesce(t.quantity,0) AS quantity
FROM orders o JOIN customers c ON c.id=o.customer_id
LEFT JOIN (SELECT order_id,sum(unit_price) AS total,count(*) AS quantity FROM items GROUP BY order_id) t ON t.order_id=o.id;

CREATE MATERIALIZED VIEW daily_sales AS
SELECT (paid_at AT TIME ZONE 'Europe/Moscow')::date AS day, sum(amount) AS revenue, count(*) AS paid
FROM payments GROUP BY 1;
CREATE UNIQUE INDEX daily_sales_day ON daily_sales(day);
CREATE TABLE report_clock(singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),refreshed_at timestamptz NOT NULL);
INSERT INTO report_clock VALUES(true,now());

CREATE FUNCTION refresh_sales() RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
BEGIN
 REFRESH MATERIALIZED VIEW public.daily_sales;
 UPDATE report_clock SET refreshed_at=clock_timestamp();
END $$;

CREATE FUNCTION place_order(buyer bigint, requested bigint[]) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE oid bigint; pid bigint; cid bigint; iid bigint; price_now numeric; started timestamptz;
BEGIN
 IF coalesce(cardinality(requested),0) NOT BETWEEN 1 AND 20 OR array_position(requested,NULL) IS NOT NULL THEN
   RAISE EXCEPTION 'В заказе должно быть от 1 до 20 сертификатов'; END IF;
 IF NOT EXISTS(SELECT FROM customers WHERE id=buyer AND role='buyer') THEN RAISE EXCEPTION 'Нужен профиль покупателя'; END IF;
 -- В READ COMMITTED следующая SQL-команда получает новый снимок после ожидания.
 PERFORM id FROM products WHERE id=ANY(requested) ORDER BY id FOR UPDATE;
 started:=clock_timestamp();
 INSERT INTO orders(customer_id,created_at,expires_at) VALUES(buyer,started,started+interval '30 minutes') RETURNING id INTO oid;
 FOREACH pid IN ARRAY requested LOOP
   SELECT price INTO price_now FROM products WHERE id=pid AND active;
   IF NOT FOUND THEN RAISE EXCEPTION 'Номинал снят с продажи'; END IF;
   SELECT c.id INTO cid FROM codes c JOIN batches b ON b.id=c.batch_id
     WHERE b.product_id=pid AND NOT EXISTS(SELECT FROM reservations r WHERE r.code_id=c.id AND r.released_at IS NULL)
     ORDER BY c.id LIMIT 1;
   IF NOT FOUND THEN RAISE EXCEPTION 'Недостаточно свободных кодов для выбранного номинала'; END IF;
   INSERT INTO items(order_id,product_id,unit_price) VALUES(oid,pid,price_now) RETURNING id INTO iid;
   INSERT INTO reservations(item_id,code_id) VALUES(iid,cid);
 END LOOP;
 RETURN oid;
END $$;

CREATE FUNCTION confirm_order(oid bigint, received numeric) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE o orders; paid_time timestamptz;
BEGIN
 SELECT * INTO o FROM orders WHERE id=oid FOR UPDATE;
 IF NOT FOUND OR o.status<>'pending' THEN RAISE EXCEPTION 'Заказ закрыт или отсутствует'; END IF;
 paid_time:=clock_timestamp();
 INSERT INTO payments(order_id,amount,paid_at) VALUES(oid,received,paid_time);
 INSERT INTO issues(reservation_id,issued_at) SELECT r.id,paid_time FROM reservations r JOIN items i ON i.id=r.item_id WHERE i.order_id=oid;
 UPDATE orders SET status='paid' WHERE id=oid;
END $$;

CREATE FUNCTION close_order(oid bigint, reason text) RETURNS void LANGUAGE plpgsql
SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE o orders;
BEGIN
 SELECT * INTO o FROM orders WHERE id=oid FOR UPDATE;
 IF NOT FOUND OR o.status<>'pending' THEN RAISE EXCEPTION 'Заказ закрыт или отсутствует'; END IF;
 IF reason IS NULL OR reason NOT IN ('cancelled','expired') OR (reason='expired' AND o.expires_at>clock_timestamp()) THEN
   RAISE EXCEPTION 'Некорректная причина завершения'; END IF;
 UPDATE reservations r SET released_at=clock_timestamp() FROM items i WHERE r.item_id=i.id AND i.order_id=oid;
 UPDATE orders SET status=reason WHERE id=oid;
END $$;

CREATE FUNCTION import_codes(pid bigint, batch_label text, tokens text[]) RETURNS bigint LANGUAGE plpgsql
SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE bid bigint;
BEGIN
 IF coalesce(cardinality(tokens),0) NOT BETWEEN 1 AND 2000 THEN RAISE EXCEPTION 'Партия должна содержать от 1 до 2000 кодов'; END IF;
 INSERT INTO batches(product_id,label) VALUES(pid,batch_label) RETURNING id INTO bid;
 INSERT INTO codes(batch_id,token) SELECT bid,unnest(tokens);
 RETURN bid;
END $$;

CREATE FUNCTION buyer_codes(oid bigint,buyer bigint) RETURNS TABLE(item_id bigint,token text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
 SELECT i.id,c.token FROM orders o JOIN items i ON i.order_id=o.id JOIN reservations r ON r.item_id=i.id
 JOIN issues x ON x.reservation_id=r.id JOIN codes c ON c.id=r.code_id
 WHERE o.id=oid AND o.customer_id=buyer AND o.status='paid'
$$;

CREATE FUNCTION product_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (OLD.service_id,OLD.nominal) IS DISTINCT FROM (NEW.service_id,NEW.nominal)
 AND (EXISTS(SELECT FROM items WHERE product_id=OLD.id) OR EXISTS(SELECT FROM batches WHERE product_id=OLD.id))
 THEN RAISE EXCEPTION 'У использованного номинала можно изменить цену и доступность'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER product_check BEFORE UPDATE ON products FOR EACH ROW EXECUTE FUNCTION product_identity();
