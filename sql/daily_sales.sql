-- Sales per day and country.
-- Contract: docs/data-contracts/daily_sales.md
-- Importes en EUR; país del cliente o 'UNKNOWN'. Qué es una venta: stg_sales (staging.sql).

DROP TABLE IF EXISTS daily_sales;
CREATE TABLE daily_sales AS
SELECT
    s.order_date                     AS sales_date,
    COALESCE(c.country, 'UNKNOWN')   AS country,  -- país no informado → UNKNOWN
    COUNT(*)                         AS orders_count,
    ROUND(SUM(s.amount_eur), 2)      AS gross_amount
FROM stg_sales s
LEFT JOIN (SELECT customer_id, MIN(NULLIF(country, '')) AS country FROM stg_customers GROUP BY customer_id) c
  ON c.customer_id = s.customer_id
GROUP BY s.order_date, COALESCE(c.country, 'UNKNOWN')
ORDER BY sales_date, country;
