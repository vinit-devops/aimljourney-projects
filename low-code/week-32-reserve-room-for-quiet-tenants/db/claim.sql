-- Compare with FIFO on exactly the same eligible population.
CREATE VIEW eligible AS
 SELECT id, row_number() OVER (PARTITION BY tenant ORDER BY id) AS turn, fair
 FROM jobs CROSS JOIN policy
 WHERE deadline > tick AND retries <= retry_limit AND NOT claimed;

CREATE TABLE fifo AS SELECT id FROM eligible ORDER BY id LIMIT 4;

BEGIN;
WITH batch AS (
 SELECT j.id FROM jobs j JOIN eligible e USING (id)
 ORDER BY CASE WHEN fair THEN turn ELSE 1 END, j.id
 LIMIT 4 FOR UPDATE OF j SKIP LOCKED
)
UPDATE jobs SET claimed = true FROM batch WHERE jobs.id = batch.id;
COMMIT;
