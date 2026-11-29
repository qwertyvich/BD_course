-- В каждом индексе порядок ключей соответствует запросу в sql/queries.
CREATE INDEX idx_orders_customer_recent
    ON orders (customer_id, created_at DESC, id DESC);

CREATE INDEX idx_orders_pending_expiry
    ON orders (expires_at, id)
    WHERE status = 'pending';

CREATE INDEX idx_audit_entity_recent
    ON audit_log (entity, entity_id, id DESC);
