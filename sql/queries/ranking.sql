WITH totals AS (
 SELECT i.product_id,count(*) AS units,sum(i.unit_price) AS revenue
 FROM items i JOIN payments p ON p.order_id=i.order_id GROUP BY i.product_id
), ranked AS (
 SELECT *,dense_rank() OVER(ORDER BY revenue DESC) AS position,
 round(100*revenue/sum(revenue) OVER(),2) AS share FROM totals
) SELECT r.position,s.name,k.nominal,k.currency,k.region,r.units,r.revenue,r.share
FROM ranked r JOIN products k ON k.id=r.product_id JOIN services s ON s.id=k.service_id
ORDER BY r.position,s.name,k.nominal,k.currency,k.region,k.id;
