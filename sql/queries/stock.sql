SELECT name,nominal,currency,region,available,reserved,sold
FROM v_stock ORDER BY available,name,nominal,currency,region,id;
