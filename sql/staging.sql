-- Staging: types and duplicates.
-- Reads the raw_* tables loaded by kivora/ingest.py.

DROP TABLE IF EXISTS stg_rejected;
CREATE TABLE stg_rejected (source TEXT, record_id TEXT, reason TEXT, day TEXT);

DROP TABLE IF EXISTS stg_orders;
CREATE TABLE stg_orders AS
SELECT DISTINCT
    r.order_id,
    r.customer_id,
    r.created_at,
    r.updated_at,
    r.status,
    r.currency,
    CAST(r.total_amount AS REAL) AS total_amount,
    substr(r.created_at, 1, 10) AS order_date
FROM raw_orders r
WHERE r.updated_at = (
    SELECT MAX(r2.updated_at) FROM raw_orders r2 WHERE r2.order_id = r.order_id
);

-- Orders with unknown currency → rejected
INSERT INTO stg_rejected (source, record_id, reason, day)
SELECT 'orders', o.order_id, 'currency not found: ' || o.currency, MIN(r._day)
FROM stg_orders o
JOIN raw_orders r ON r.order_id = o.order_id
WHERE o.currency NOT IN (SELECT currency FROM ref_fx_rates)
GROUP BY o.order_id, o.currency;

-- Orders with null or empty amount → rejected
INSERT INTO stg_rejected (source, record_id, reason, day)
SELECT 'orders', o.order_id, 'invalid amount: null', MIN(r._day)
FROM stg_orders o
JOIN raw_orders r ON r.order_id = o.order_id
WHERE r.total_amount IS NULL OR r.total_amount = ''
GROUP BY o.order_id;

DROP TABLE IF EXISTS stg_customers;
CREATE TABLE stg_customers AS
SELECT DISTINCT
    customer_id,
    name,
    country,
    signup_date
FROM raw_customers;

DROP TABLE IF EXISTS stg_payments;
CREATE TABLE stg_payments AS
SELECT
    payment_id,
    order_id,
    paid_at,
    method,
    status,
    CAST(amount AS REAL) AS amount
FROM raw_payments;
