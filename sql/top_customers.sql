-- The 10 customers who bought the most over the whole period.
-- Importes en EUR. Qué es una venta: stg_sales (staging.sql).

DROP TABLE IF EXISTS top_customers;
CREATE TABLE top_customers AS
SELECT
    customer_id,
    COUNT(*)                    AS orders_count,
    ROUND(SUM(amount_eur), 2)   AS gross_amount
FROM stg_sales
GROUP BY customer_id
ORDER BY gross_amount DESC, customer_id
LIMIT 10;
