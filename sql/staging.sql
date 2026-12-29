-- Staging: types, duplicates and rejected records.
-- Reads the raw_* tables loaded by kivora/ingest.py.
-- stg_sales is the single definition of a valid sale; every output table uses it.
-- stg_rejected is only a log of discarded records: never filter by it.

DROP TABLE IF EXISTS stg_rejected;
CREATE TABLE stg_rejected (source TEXT, record_id TEXT, reason TEXT, day TEXT);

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

-- Every delivered copy of each order; copy_rank = 1 is the one in use (latest updated_at).
DROP TABLE IF EXISTS stg_order_copies;
CREATE TABLE stg_order_copies AS
SELECT
    r.*,
    ROW_NUMBER() OVER (
        PARTITION BY order_id ORDER BY updated_at DESC, _day DESC, rowid DESC
    ) AS copy_rank
FROM raw_orders r;

DROP TABLE IF EXISTS stg_orders;
CREATE TABLE stg_orders AS
SELECT
    c.order_id,
    c.customer_id,
    c.created_at,
    c.updated_at,
    c.status,
    c.currency,
    CAST(NULLIF(c.total_amount, '') AS REAL) AS total_amount,
    madrid_date(c.created_at) AS order_date,
    c._day,
    -- Why the order is not a sale; NULL if it is.
    CASE
        WHEN c.status = 'cancelled' THEN 'order cancelled'
        WHEN fx.currency IS NULL THEN 'currency not found: ' || COALESCE(c.currency, '')
        WHEN NULLIF(c.total_amount, '') IS NULL THEN 'invalid amount: null'
        WHEN NOT EXISTS (SELECT 1 FROM stg_payments p
                         WHERE p.order_id = c.order_id AND p.status = 'captured')
            THEN 'no captured payment'
    END AS reject_reason
FROM stg_order_copies c
LEFT JOIN ref_fx_rates fx ON fx.currency = c.currency
WHERE c.copy_rank = 1;

-- Valid sales, converted to EUR and rounded per order.
DROP TABLE IF EXISTS stg_sales;
CREATE TABLE stg_sales AS
SELECT
    o.order_id,
    o.customer_id,
    o.created_at,
    o.order_date,
    o.currency,
    o.total_amount,
    ROUND(o.total_amount * CAST(fx.rate_to_eur AS REAL), 2) AS amount_eur
FROM stg_orders o
JOIN ref_fx_rates fx ON fx.currency = o.currency
WHERE o.reject_reason IS NULL;

INSERT INTO stg_rejected (source, record_id, reason, day)
SELECT 'orders', order_id, reject_reason, _day
FROM stg_orders
WHERE reject_reason IS NOT NULL;

-- Order copies that are not used: repeated deliveries and older versions
INSERT INTO stg_rejected (source, record_id, reason, day)
SELECT 'orders', c.order_id,
       CASE WHEN c.customer_id IS k.customer_id
             AND c.created_at IS k.created_at
             AND c.updated_at IS k.updated_at
             AND c.status IS k.status
             AND c.currency IS k.currency
             AND c.total_amount IS k.total_amount
            THEN 'duplicate record'
            ELSE 'superseded by newer version' END,
       c._day
FROM stg_order_copies c
JOIN stg_order_copies k ON k.order_id = c.order_id AND k.copy_rank = 1
WHERE c.copy_rank > 1;

DROP TABLE IF EXISTS stg_customers;
CREATE TABLE stg_customers AS
SELECT DISTINCT
    customer_id,
    name,
    country,
    signup_date
FROM raw_customers;

-- Exact customer copies removed by the DISTINCT above
INSERT INTO stg_rejected (source, record_id, reason, day)
SELECT 'customers', customer_id, 'duplicate record', _day
FROM (
    SELECT customer_id, _day,
           ROW_NUMBER() OVER (
               PARTITION BY customer_id, name, country, signup_date ORDER BY _day, rowid
           ) AS copy_rank
    FROM raw_customers
)
WHERE copy_rank > 1;
