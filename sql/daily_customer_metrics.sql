-- Metrics per (day, customer): orders, refunds, net amounts in EUR.
-- El día es natural en Europe/Madrid (madrid_date), coherente con daily_sales.
-- Decisions: D1 (refund date), D7 (last_purchase_date global), D8 (round before aggregate).

DROP TABLE IF EXISTS daily_customer_metrics;
CREATE TABLE daily_customer_metrics AS
WITH all_days AS (
    -- Every (metric_date, customer_id) that appears in confirmed orders or refunds
    SELECT DISTINCT madrid_date(o.created_at) AS metric_date, o.customer_id
    FROM stg_orders o
    WHERE o.status = 'confirmed'
      AND o.currency IN (SELECT currency FROM ref_fx_rates)
    UNION
    SELECT DISTINCT madrid_date(r.refunded_at) AS metric_date, so.customer_id
    FROM stg_refunds r
    JOIN stg_orders so ON so.order_id = r.order_id
),
order_agg AS (
    SELECT
        madrid_date(o.created_at)                                                    AS metric_date,
        o.customer_id,
        COUNT(DISTINCT o.order_id)                                            AS orders_count,
        SUM(ROUND(CAST(o.total_amount AS REAL) * CAST(fx.rate_to_eur AS REAL), 2)) AS gross_amount
    FROM stg_orders o
    JOIN ref_fx_rates fx ON fx.currency = o.currency
    WHERE o.status = 'confirmed'
    GROUP BY madrid_date(o.created_at), o.customer_id
),
refund_agg AS (
    SELECT
        madrid_date(r.refunded_at)  AS metric_date,
        so.customer_id,
        SUM(r.amount_eur)    AS refunded_amount,
        COUNT(*)             AS refunds_count
    FROM stg_refunds r
    JOIN stg_orders so ON so.order_id = r.order_id
    GROUP BY madrid_date(r.refunded_at), so.customer_id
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
    (SELECT MAX(madrid_date(o2.created_at))
     FROM stg_orders o2
     WHERE o2.customer_id = d.customer_id
       AND o2.status = 'confirmed'
       AND o2.currency IN (SELECT currency FROM ref_fx_rates)
       AND madrid_date(o2.created_at) <= d.metric_date)                                  AS last_purchase_date
FROM all_days d
LEFT JOIN (SELECT customer_id, MIN(NULLIF(country, '')) AS country FROM stg_customers GROUP BY customer_id) c
       ON c.customer_id = d.customer_id
LEFT JOIN order_agg oa     ON oa.metric_date = d.metric_date AND oa.customer_id = d.customer_id
LEFT JOIN refund_agg ra    ON ra.metric_date = d.metric_date AND ra.customer_id = d.customer_id
ORDER BY d.metric_date, d.customer_id;
