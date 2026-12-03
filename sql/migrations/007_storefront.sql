-- Расширяем прежний каталог, сохраняя товары, цены и историю покупок.
ALTER TABLE products
    ADD COLUMN title text NOT NULL DEFAULT '' CHECK (length(title) <= 120),
    ADD COLUMN description text NOT NULL DEFAULT '' CHECK (length(description) <= 2000),
    ADD COLUMN region text NOT NULL DEFAULT 'Международный' CHECK (length(trim(region)) BETWEEN 1 AND 70),
    ADD COLUMN currency text NOT NULL DEFAULT 'RUB' CHECK (currency ~ '^[A-Z]{3}$'),
    ADD COLUMN image_data bytea CHECK (octet_length(image_data) <= 2097152),
    ADD COLUMN image_type text CHECK (image_type IN ('image/png','image/jpeg','image/webp'));
ALTER TABLE products ADD CONSTRAINT product_image_pair CHECK ((image_data IS NULL) = (image_type IS NULL));
ALTER TABLE products DROP CONSTRAINT products_service_id_nominal_key;
ALTER TABLE products ADD UNIQUE (service_id, nominal, currency, region);

CREATE OR REPLACE FUNCTION product_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (OLD.service_id,OLD.nominal,OLD.currency,OLD.region)
    IS DISTINCT FROM (NEW.service_id,NEW.nominal,NEW.currency,NEW.region)
 AND (EXISTS(SELECT FROM items WHERE product_id=OLD.id)
      OR EXISTS(SELECT FROM batches WHERE product_id=OLD.id)) THEN
   RAISE EXCEPTION 'У использованного товара можно изменить описание, изображение, цену и доступность';
 END IF;
 RETURN NEW;
END $$;

-- Обычное представление не переносит изображения в каждую строку каталога.
CREATE OR REPLACE VIEW v_stock AS
SELECT p.id,p.service_id,s.name,p.nominal,p.price,p.active,
 count(c.id) FILTER (WHERE r.id IS NULL) AS available,
 count(r.id) FILTER (WHERE x.reservation_id IS NULL) AS reserved,
 count(x.reservation_id) AS sold,
 p.title,p.description,p.region,p.currency,(p.image_data IS NOT NULL) AS has_image
FROM products p JOIN services s ON s.id=p.service_id
LEFT JOIN batches b ON b.product_id=p.id LEFT JOIN codes c ON c.batch_id=b.id
LEFT JOIN reservations r ON r.code_id=c.id AND r.released_at IS NULL
LEFT JOIN issues x ON x.reservation_id=r.id GROUP BY p.id,s.name;

ALTER TABLE customers ADD COLUMN guest_expires_at timestamptz;
UPDATE customers SET guest_expires_at=clock_timestamp()+interval '3 months'
WHERE guest_key_hash IS NOT NULL;
ALTER TABLE customers ADD CONSTRAINT guest_expiry_pair
 CHECK ((guest_key_hash IS NULL) = (guest_expires_at IS NULL));
CREATE OR REPLACE FUNCTION create_guest_buyer(access_hash text) RETURNS bigint
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
 INSERT INTO customers(name,guest_key_hash,guest_expires_at)
 VALUES('Гость',access_hash,clock_timestamp()+interval '3 months') RETURNING id
$$;

-- Регистрация превращает гостя в аккаунт с тем же id и теми же покупками.
CREATE FUNCTION register_guest_buyer(access_hash text,display_name text,address text,hashed text)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
DECLARE buyer bigint;
BEGIN
 UPDATE customers SET name=display_name,email=lower(address),password_hash=hashed,
   guest_key_hash=NULL,guest_expires_at=NULL
 WHERE guest_key_hash=access_hash AND guest_expires_at>clock_timestamp() RETURNING id INTO buyer;
 IF NOT FOUND THEN RAISE EXCEPTION 'Срок гостевого доступа истёк. Откройте регистрацию заново'; END IF;
 RETURN buyer;
END $$;
