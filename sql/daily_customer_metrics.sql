-- Metrics per (day, customer): orders, refunds, net amounts in EUR.
-- El día es natural en Europe/Madrid (madrid_date), coherente con daily_sales.
-- Qué es una venta: stg_sales (staging.sql), la misma definición que daily_sales.
-- Decisions: D1 (refund date), D7 (last_purchase_date global), D8 (round before aggregate).

DROP TABLE IF EXISTS daily_customer_metrics;
CREATE TABLE daily_customer_metrics AS
WITH all_days AS (
    -- Every (metric_date, customer_id) with valid sales or refunds
    SELECT order_date AS metric_date, customer_id FROM stg_sales
    UNION
    SELECT madrid_date(refunded_at), customer_id FROM stg_refunds
),
order_agg AS (
    SELECT
        order_date      AS metric_date,
        customer_id,
        COUNT(*)        AS orders_count,
        SUM(amount_eur) AS gross_amount
    FROM stg_sales
    GROUP BY order_date, customer_id
),
refund_agg AS (
    SELECT
        madrid_date(refunded_at) AS metric_date,
        customer_id,
        SUM(amount_eur)          AS refunded_amount,
        COUNT(*)                 AS refunds_count
    FROM stg_refunds
    GROUP BY madrid_date(refunded_at), customer_id
)
SELECT
    d.metric_date,
    d.customer_id,
    COALESCE(c.country, 'UNKNOWN')                                                              AS country,
    COALESCE(oa.orders_count, 0)                                                                AS orders_count,
    printf('%.2f', ROUND(COALESCE(oa.gross_amount, 0.0), 2))                                   AS gross_amount,
    printf('%.2f', ROUND(COALESCE(ra.refunded_amount, 0.0), 2))                                AS refunded_amount,
    printf('%.2f', ROUND(COALESCE(oa.gross_amount, 0.0) - COALESCE(ra.refunded_amount, 0.0), 2)) AS net_amount,
    COALESCE(ra.refunds_count, 0)                                                               AS refunds_count,
    (SELECT MAX(s.order_date)
     FROM stg_sales s
     WHERE s.customer_id = d.customer_id
       AND s.order_date <= d.metric_date)                                                       AS last_purchase_date
FROM all_days d
LEFT JOIN (SELECT customer_id, MIN(NULLIF(country, '')) AS country FROM stg_customers GROUP BY customer_id) c
       ON c.customer_id = d.customer_id
LEFT JOIN order_agg oa     ON oa.metric_date = d.metric_date AND oa.customer_id = d.customer_id
LEFT JOIN refund_agg ra    ON ra.metric_date = d.metric_date AND ra.customer_id = d.customer_id
ORDER BY d.metric_date, d.customer_id;
