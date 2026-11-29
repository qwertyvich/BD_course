SELECT c.name,c.email,count(*) AS purchases,sum(p.amount) AS revenue
FROM customers c JOIN orders o ON o.customer_id=c.id JOIN payments p ON p.order_id=o.id
GROUP BY c.id HAVING count(*)>=2 ORDER BY revenue DESC,c.id;
