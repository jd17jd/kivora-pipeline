-- Sales per day and country.
-- Contract: docs/data-contracts/daily_sales.md
-- Importes en EUR (importe × rate_to_eur); país del cliente o 'UNKNOWN';
-- se excluyen los pedidos rechazados (moneda no convertible o importe nulo).

DROP TABLE IF EXISTS daily_sales;
CREATE TABLE daily_sales AS
SELECT
    o.order_date                                                              AS sales_date,
    COALESCE(c.country, 'UNKNOWN')                                            AS country,  -- país no informado → UNKNOWN
    COUNT(*)                                                                  AS orders_count,
    ROUND(SUM(ROUND(CAST(o.total_amount AS REAL) * CAST(fx.rate_to_eur AS REAL), 2)), 2) AS gross_amount
FROM stg_orders o
JOIN ref_fx_rates fx
  ON fx.currency = o.currency
LEFT JOIN (SELECT customer_id, MIN(NULLIF(country, '')) AS country FROM stg_customers GROUP BY customer_id) c
  ON c.customer_id = o.customer_id
WHERE o.status <> 'cancelled'
  AND EXISTS (SELECT 1 FROM stg_payments p
              WHERE p.order_id = o.order_id AND p.status = 'captured')
  AND o.order_id NOT IN (SELECT record_id FROM stg_rejected WHERE source = 'orders')
GROUP BY o.order_date, country
ORDER BY sales_date, country;
