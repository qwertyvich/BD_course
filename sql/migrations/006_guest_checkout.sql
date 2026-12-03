-- У гостя нет учётной записи для входа: почта и пароль не запрашиваются.
-- Хеш случайного ключа связывает покупателя с отдельной cookie браузера.
ALTER TABLE customers ADD COLUMN guest_key_hash text UNIQUE;
ALTER TABLE customers ALTER COLUMN email DROP NOT NULL;
ALTER TABLE customers ALTER COLUMN password_hash DROP NOT NULL;
ALTER TABLE customers ADD CONSTRAINT customer_identity_kind CHECK (
    (guest_key_hash IS NULL AND email IS NOT NULL AND password_hash IS NOT NULL)
    OR
    (guest_key_hash IS NOT NULL AND guest_key_hash ~ '^[0-9a-f]{64}$'
     AND email IS NULL AND password_hash IS NULL AND role = 'buyer')
);

CREATE FUNCTION create_guest_buyer(access_hash text) RETURNS bigint
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
    INSERT INTO customers(name,email,password_hash,guest_key_hash)
    VALUES ('Гость',NULL,NULL,access_hash) RETURNING id
$$;
