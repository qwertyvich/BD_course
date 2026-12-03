SELECT o.id, o.expires_at
FROM orders AS o
WHERE o.status = 'pending'
  AND o.submitted_at IS NULL
  AND o.expires_at <= %(as_of)s
ORDER BY o.expires_at, o.id
LIMIT 100
