-- Сравнение с предыдущим календарным днём, в том числе после дней без продаж.
WITH calendar AS (
 SELECT current_date - n AS day FROM generate_series(0,14)n
), filled AS (
 SELECT c.day,coalesce(d.revenue,0) AS revenue,coalesce(d.paid,0) AS paid
 FROM calendar c LEFT JOIN daily_sales d USING(day)
), compared AS (
 SELECT *,revenue-lag(revenue) OVER(ORDER BY day) AS delta FROM filled
) SELECT * FROM compared WHERE day>current_date-14 ORDER BY day;
