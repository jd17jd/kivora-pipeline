-- Staging for refunds: reject bad records, convert to EUR using ORDER currency (D5), build stg_refunds.
-- Requires stg_rejected, stg_orders and stg_sales (from staging.sql).
-- The refund's own currency field is ignored by contract (D5).

-- One row per delivered refund; copy_rank = 1 is the first delivery, the one in use (D2).
-- reject_reason is the first rule the refund breaks, NULL if none.
-- Process date (D12) = MAX(_day) = última carpeta del inbox (determinista, no date('now')).
DROP TABLE IF EXISTS stg_refund_copies;
CREATE TABLE stg_refund_copies AS
SELECT
    r.refund_id,
    r.order_id,
    r.refunded_at,
    CAST(r.amount AS REAL) AS amount,
    r._day,
    r.copy_rank,
    CASE
        WHEN r.copy_rank > 1 THEN 'duplicate record'
        WHEN NULLIF(r.amount, '') IS NULL THEN 'invalid amount: null'
        WHEN o.order_id IS NULL THEN 'order not found: ' || COALESCE(r.order_id, '')
        WHEN o.status = 'cancelled'
            THEN 'order not confirmed: ' || r.order_id || ' (status=' || o.status || ')'
        WHEN o.reject_reason = 'no captured payment' THEN 'order not paid: ' || r.order_id
        WHEN o.reject_reason IS NOT NULL THEN 'order rejected: ' || r.order_id
        WHEN CAST(r.amount AS REAL) < 0 THEN 'invalid amount: negative'
        WHEN DATE(r.refunded_at) IS NULL THEN 'invalid date'
        WHEN DATE(r.refunded_at) < DATE(o.created_at) THEN 'refund before order: ' || r.order_id
        WHEN DATE(r.refunded_at) > (SELECT MAX(_day) FROM raw_orders)
            THEN 'refund date in the future: ' || r.order_id
    END AS reject_reason
FROM (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY refund_id ORDER BY _day, rowid) AS copy_rank
    FROM raw_refunds
) r
LEFT JOIN stg_orders o ON o.order_id = r.order_id;

-- Refunds that do not fit in what is left of their order (D14) → rejected.
-- Se recorren por orden de fecha y se comparan en la moneda del pedido, para que el
-- redondeo a EUR no rechace una devolución total. Una rechazada no consume importe.
UPDATE stg_refund_copies
SET reject_reason = 'refund exceeds order: ' || order_id
WHERE copy_rank = 1 AND refund_id IN (
    WITH RECURSIVE seq AS (
        SELECT r.refund_id, r.order_id, r.amount, s.total_amount,
               ROW_NUMBER() OVER (PARTITION BY r.order_id ORDER BY r.refunded_at, r.refund_id) AS n
        FROM stg_refund_copies r
        JOIN stg_sales s ON s.order_id = r.order_id
        WHERE r.reject_reason IS NULL
    ),
    walk (refund_id, order_id, n, fits, refunded) AS (
        SELECT refund_id, order_id, n,
               amount <= total_amount + 0.005,
               CASE WHEN amount <= total_amount + 0.005 THEN amount ELSE 0 END
        FROM seq
        WHERE n = 1
        UNION ALL
        SELECT q.refund_id, q.order_id, q.n,
               w.refunded + q.amount <= q.total_amount + 0.005,
               w.refunded + CASE WHEN w.refunded + q.amount <= q.total_amount + 0.005
                                 THEN q.amount ELSE 0 END
        FROM walk w
        JOIN seq q ON q.order_id = w.order_id AND q.n = w.n + 1
    )
    SELECT refund_id FROM walk WHERE NOT fits
);

INSERT INTO stg_rejected (source, record_id, reason, day)
SELECT 'refunds', refund_id, reject_reason, _day
FROM stg_refund_copies
WHERE reject_reason IS NOT NULL;

DROP TABLE IF EXISTS stg_refunds;
CREATE TABLE stg_refunds AS
SELECT
    r.refund_id,
    r.order_id,
    s.customer_id,
    r.refunded_at,
    r.amount,
    ROUND(r.amount * CAST(fx.rate_to_eur AS REAL), 2) AS amount_eur,
    s.currency,
    r._day
FROM stg_refund_copies r
JOIN stg_sales s ON s.order_id = r.order_id
JOIN ref_fx_rates fx ON fx.currency = s.currency
WHERE r.reject_reason IS NULL;
