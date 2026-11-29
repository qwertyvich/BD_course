SELECT id, entity, entity_id, action, at, actor, old_data, new_data
FROM audit_log
WHERE entity = 'orders' AND entity_id = %(order_id)s
ORDER BY id DESC
LIMIT 25
