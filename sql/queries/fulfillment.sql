SELECT s.name,count(*) AS units,round(avg(extract(epoch FROM (p.paid_at-o.created_at)))/60,1) AS minutes
FROM payments p JOIN orders o ON o.id=p.order_id JOIN items i ON i.order_id=o.id
JOIN products k ON k.id=i.product_id JOIN services s ON s.id=k.service_id GROUP BY s.id ORDER BY minutes DESC,s.id;
