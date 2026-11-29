CREATE FUNCTION register_buyer(display_name text, address text, hashed text) RETURNS bigint
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
 INSERT INTO customers(name,email,password_hash) VALUES(display_name,lower(address),hashed) RETURNING id
$$;
