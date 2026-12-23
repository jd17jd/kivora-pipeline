-- Staging for refunds: reject bad records, convert to EUR using ORDER currency (D5), build stg_refunds.
-- Requires stg_rejected (from staging.sql) and stg_orders to exist.
-- The refund's own currency field is ignored by contract (D5).
-- Rejection cascade: null amount → order not found → order not confirmed →
--   negative amount (D10) → before order (D11) → future date (D12).

-- Refunds with null amount → rejected
INSERT INTO stg_rejected (source, record_id, reason, day)
SELECT 'refunds', refund_id, 'invalid amount: null', _day
FROM raw_refunds
WHERE amount IS NULL;

-- Refunds with order_id not found at all → rejected
INSERT INTO stg_rejected (source, record_id, reason, day)
SELECT 'refunds', refund_id, 'order not found: ' || order_id, _day
FROM raw_refunds
WHERE order_id NOT IN (SELECT DISTINCT order_id FROM stg_orders)
  AND amount IS NOT NULL;

-- Refunds whose order exists but status ≠ confirmed (D8) → rejected
INSERT INTO stg_rejected (source, record_id, reason, day)
SELECT 'refunds', r.refund_id,
       'order not confirmed: ' || r.order_id || ' (status=' || o.status || ')', r._day
FROM raw_refunds r
JOIN stg_orders o ON o.order_id = r.order_id
WHERE o.status <> 'confirmed'
  AND r.amount IS NOT NULL;

-- Refunds with negative amount (D10) → rejected
INSERT INTO stg_rejected (source, record_id, reason, day)
SELECT 'refunds', r.refund_id, 'invalid amount: negative', r._day
FROM raw_refunds r
JOIN stg_orders o ON o.order_id = r.order_id AND o.status = 'confirmed'
WHERE CAST(r.amount AS REAL) < 0;

-- Refunds dated before their order (D11) → rejected
INSERT INTO stg_rejected (source, record_id, reason, day)
SELECT 'refunds', r.refund_id, 'refund before order: ' || r.order_id, r._day
FROM raw_refunds r
JOIN stg_orders o ON o.order_id = r.order_id AND o.status = 'confirmed'
WHERE CAST(r.amount AS REAL) >= 0
  AND DATE(r.refunded_at) < DATE(o.created_at);

-- Refunds dated after the process date (D12) → rejected
-- Process date = MAX(_day) = última carpeta del inbox (determinista, no date('now')).
-- Se usa el último día entregado, no MAX(created_at), para no marcar como "futura"
-- una devolución legítima fechada después del último pedido pero dentro del periodo.
INSERT INTO stg_rejected (source, record_id, reason, day)
SELECT 'refunds', r.refund_id, 'refund date in the future: ' || r.order_id, r._day
FROM raw_refunds r
JOIN stg_orders o ON o.order_id = r.order_id AND o.status = 'confirmed'
WHERE CAST(r.amount AS REAL) >= 0
  AND DATE(r.refunded_at) >= DATE(o.created_at)
  AND DATE(r.refunded_at) > (SELECT MAX(_day) FROM raw_orders);

DROP TABLE IF EXISTS stg_refunds;
CREATE TABLE stg_refunds AS
SELECT
    r.refund_id,
    r.order_id,
    r.refunded_at,
    ROUND(CAST(r.amount AS REAL) * CAST(fx.rate_to_eur AS REAL), 2) AS amount_eur,
    o.currency,
    r._day
FROM raw_refunds r
JOIN stg_orders o ON o.order_id = r.order_id AND o.status = 'confirmed'
JOIN ref_fx_rates fx ON fx.currency = o.currency
WHERE r.amount IS NOT NULL
  AND CAST(r.amount AS REAL) >= 0
  AND DATE(r.refunded_at) >= DATE(o.created_at)
  AND DATE(r.refunded_at) <= (SELECT MAX(_day) FROM raw_orders);
