-- The local twin of the visual job: the same five steps, plus a bookmark that remembers finished files.
CREATE TABLE IF NOT EXISTS bookmark (file VARCHAR PRIMARY KEY);
CREATE TABLE IF NOT EXISTS runs (run INT, new_files INT, rows_read INT, rows_written INT);

BEGIN;
-- 1. Source: only files that no earlier run has finished.
CREATE OR REPLACE TEMP TABLE source AS
SELECT * FROM read_csv('fixtures/incoming/*.csv', all_varchar = true, filename = true)
WHERE filename NOT IN (SELECT file FROM bookmark);

-- 2. Filter: completed orders with a valid amount.
CREATE OR REPLACE TEMP TABLE kept AS
SELECT * FROM source WHERE status = 'completed' AND regexp_full_match(amount, '[0-9]+[.][0-9]{2}');

-- 3 and 4. Drop the internal fields, then set the types.
CREATE OR REPLACE TEMP TABLE typed AS
SELECT order_id, order_date::DATE AS order_date, product, quantity::INT AS quantity, amount::DOUBLE AS amount FROM kept;

-- 5. Target: add Parquet files. Like the Glue target, this never replaces earlier files.
COPY (SELECT *, strftime(order_date, '%Y-%m') AS month FROM typed)
  TO 'out/clean' (FORMAT parquet, COMPRESSION snappy, PARTITION_BY (month), APPEND, FILENAME_PATTERN 'part_{uuid}');

INSERT INTO runs SELECT (SELECT count(*) + 1 FROM runs), (SELECT count(DISTINCT filename) FROM source),
                        (SELECT count(*) FROM source), (SELECT count(*) FROM typed);
INSERT INTO bookmark SELECT DISTINCT filename FROM source;
COMMIT;
