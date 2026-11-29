-- Миграция применима и к заказам, созданным до ввода срока резерва.
ALTER TABLE orders ADD COLUMN expires_at timestamptz;
UPDATE orders SET expires_at=created_at + interval '30 minutes';
ALTER TABLE orders ALTER COLUMN expires_at SET NOT NULL;
ALTER TABLE orders ADD CONSTRAINT positive_reserve_window CHECK (expires_at > created_at);
