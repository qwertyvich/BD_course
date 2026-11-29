SELECT c.name,c.email FROM customers c WHERE role='buyer' AND NOT EXISTS
(SELECT FROM orders o WHERE o.customer_id=c.id) ORDER BY c.name,c.id;
