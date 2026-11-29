REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO store_app;
GRANT SELECT ON customers,services,products,batches,orders,items,payments,audit_log,
 v_stock,v_orders,daily_sales,report_clock TO store_app;
GRANT SELECT (id,batch_id) ON codes TO store_app;
GRANT INSERT,UPDATE,DELETE ON services,products TO store_app;
GRANT USAGE ON SEQUENCE services_id_seq,products_id_seq TO store_app;
GRANT EXECUTE ON FUNCTION place_order(bigint,bigint[]),confirm_order(bigint,numeric),close_order(bigint,text),
 import_codes(bigint,text,text[]),buyer_codes(bigint,bigint),refresh_sales() TO store_app;
GRANT EXECUTE ON FUNCTION register_buyer(text,text,text) TO store_app;
