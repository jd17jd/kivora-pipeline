-- The 10 customers who bought the most over the whole period.
-- Importes en EUR (importe × rate_to_eur); se excluyen los pedidos rechazados.

DROP TABLE IF EXISTS top_customers;
CREATE TABLE top_customers AS
SELECT
    o.customer_id,
    COUNT(*)                                                                  AS orders_count,
    ROUND(SUM(ROUND(CAST(o.total_amount AS REAL) * CAST(fx.rate_to_eur AS REAL), 2)), 2) AS gross_amount
FROM stg_orders o
JOIN ref_fx_rates fx
  ON fx.currency = o.currency
WHERE o.status <> 'cancelled'
  AND EXISTS (SELECT 1 FROM stg_payments p
              WHERE p.order_id = o.order_id AND p.status = 'captured')
  AND o.order_id NOT IN (SELECT record_id FROM stg_rejected WHERE source = 'orders')
GROUP BY o.customer_id
ORDER BY gross_amount DESC, o.customer_id
LIMIT 10;
