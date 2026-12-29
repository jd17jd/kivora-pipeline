-- Export view: only the contractual columns (source, record_id, reason).
DROP VIEW IF EXISTS rejected;
CREATE VIEW rejected AS
SELECT source, record_id, reason
FROM stg_rejected
ORDER BY source, record_id, reason;
