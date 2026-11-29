SELECT o.id, o.customer_id, o.status, o.created_at, o.expires_at
FROM orders AS o
WHERE o.customer_id = %(customer_id)s
ORDER BY o.created_at DESC, o.id DESC
LIMIT 25
