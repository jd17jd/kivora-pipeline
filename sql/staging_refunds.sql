-- Staging for refunds: reject bad records, convert to EUR, build stg_refunds.
-- Requires stg_rejected (from staging.sql) and stg_orders to exist.

-- Refunds with unknown currency → rejected
INSERT INTO stg_rejected (source, record_id, reason, day)
SELECT 'refunds', refund_id, 'currency not found: ' || currency, _day
FROM raw_refunds
WHERE currency NOT IN (SELECT currency FROM ref_fx_rates);

-- Refunds with null amount → rejected
INSERT INTO stg_rejected (source, record_id, reason, day)
SELECT 'refunds', refund_id, 'invalid amount: null', _day
FROM raw_refunds
WHERE amount IS NULL
  AND currency IN (SELECT currency FROM ref_fx_rates);

-- Refunds with order_id not found at all → rejected
INSERT INTO stg_rejected (source, record_id, reason, day)
SELECT 'refunds', refund_id, 'order not found: ' || order_id, _day
FROM raw_refunds
WHERE order_id NOT IN (SELECT DISTINCT order_id FROM stg_orders)
  AND currency IN (SELECT currency FROM ref_fx_rates)
  AND amount IS NOT NULL;

-- Refunds whose order exists but status ≠ confirmed (D9) → rejected
INSERT INTO stg_rejected (source, record_id, reason, day)
SELECT 'refunds', r.refund_id,
       'order not confirmed: ' || r.order_id || ' (status=' || o.status || ')', r._day
FROM raw_refunds r
JOIN stg_orders o ON o.order_id = r.order_id
WHERE o.status <> 'confirmed'
  AND r.currency IN (SELECT currency FROM ref_fx_rates)
  AND r.amount IS NOT NULL;

DROP TABLE IF EXISTS stg_refunds;
CREATE TABLE stg_refunds AS
SELECT
    r.refund_id,
    r.order_id,
    r.refunded_at,
    ROUND(CAST(r.amount AS REAL) * CAST(fx.rate_to_eur AS REAL), 2) AS amount_eur,
    r.currency,
    r._day
FROM raw_refunds r
JOIN ref_fx_rates fx ON fx.currency = r.currency
JOIN stg_orders o ON o.order_id = r.order_id AND o.status = 'confirmed'
WHERE r.amount IS NOT NULL;
