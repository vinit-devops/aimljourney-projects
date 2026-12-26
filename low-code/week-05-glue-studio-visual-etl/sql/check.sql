-- Checks the Parquet files, then checks that the Glue job file describes the same work.
CREATE TEMP TABLE clean AS SELECT * EXCLUDE (month) FROM read_parquet('out/clean/**/*.parquet', hive_partitioning = true);
COPY (SELECT count(*) AS row_count, count(DISTINCT order_id) AS orders, round(sum(amount), 2) AS revenue FROM clean) TO 'out/totals.csv' (HEADER);
COPY (SELECT product, sum(quantity) AS items, round(sum(amount), 2) AS revenue FROM clean GROUP BY product ORDER BY revenue DESC) TO 'out/products.csv' (HEADER);
COPY (FROM runs ORDER BY run) TO 'out/runs.csv' (HEADER);
COPY (SELECT order_id, status, amount, CASE WHEN status <> 'completed' THEN 'not completed' ELSE 'amount is not a number' END AS reason
      FROM read_csv('fixtures/incoming/*.csv', all_varchar = true)
      WHERE order_id NOT IN (SELECT order_id FROM clean) ORDER BY order_id) TO 'out/discarded.csv' (HEADER);

-- One row for each node of the visual job.
CREATE TEMP TABLE job AS SELECT content::JSON AS j FROM read_text('aws/visual-job.json');
CREATE TEMP TABLE nodes AS
SELECT id, json_keys(j->'CodeGenConfigurationNodes'->id)[1] AS kind, j->'CodeGenConfigurationNodes'->id->kind AS body
FROM job, unnest(json_keys(j->'CodeGenConfigurationNodes')) AS k(id);
COPY (SELECT id, kind, body->>'Name' AS name, coalesce(body->>'$.Inputs[0]', '') AS input FROM nodes ORDER BY id) TO 'out/job_nodes.csv' (HEADER);
CREATE TEMP TABLE mapping AS
SELECT unnest(from_json(body->'Mapping', '[{"FromPath":["VARCHAR"],"ToKey":"VARCHAR","ToType":"VARCHAR"}]'), recursive := true) FROM nodes WHERE kind = 'ApplyMapping';
CREATE TEMP TABLE policy AS
SELECT unnest(from_json(content::JSON->'Statement', '["JSON"]')) AS s FROM read_text('aws/role-policy.json');

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'twelve rows in and nine rows out', (SELECT rows_read = 12 AND rows_written = 9 FROM runs WHERE run = 1)),
    (2, 'running the job again adds nothing',
        (SELECT rows_written = 0 FROM runs WHERE run = 2) AND (SELECT count(*) = count(DISTINCT order_id) FROM clean)),
    (3, 'the internal fields are gone', (SELECT count(*) = 0 FROM duckdb_columns() WHERE table_name = 'clean' AND column_name IN ('internal_note', 'status'))),
    (4, 'the amount is a number and adds up',
        (SELECT count(*) = 1 FROM duckdb_columns() WHERE table_name = 'clean' AND column_name = 'amount' AND data_type = 'DOUBLE')
        AND (SELECT abs(sum(amount) - 542.60) < 0.001 FROM clean)),
    (5, 'the Glue job has the same five steps in the same order',
        (SELECT list(kind ORDER BY id) = ['S3CsvSource', 'Filter', 'DropFields', 'ApplyMapping', 'S3GlueParquetTarget']
                AND bool_and(id = 'node-1' OR (body->>'$.Inputs[0]') = 'node-' || (right(id, 1)::INT - 1)) FROM nodes)),
    (6, 'the Glue job maps the same columns and types',
        (SELECT list(m.ToKey ORDER BY m.ToKey) = ['amount', 'order_date', 'order_id', 'product', 'quantity']
                AND bool_and(m.FromPath[1] = m.ToKey AND c.data_type = CASE m.ToType WHEN 'string' THEN 'VARCHAR' WHEN 'int' THEN 'INTEGER' ELSE upper(m.ToType) END)
         FROM mapping m JOIN duckdb_columns() c ON c.table_name = 'clean' AND c.column_name = m.ToKey)),
    (7, 'the Glue job is small and stops and remembers finished files',
        (SELECT (j->>'JobMode') = 'VISUAL' AND (j->>'NumberOfWorkers')::INT = 2 AND (j->>'Timeout')::INT <= 10 AND (j->>'MaxRetries')::INT = 0
                AND (j->'DefaultArguments'->>'--job-bookmark-option') = 'job-bookmark-enable' FROM job)),
    (8, 'the role never allows every action or every bucket',
        (SELECT bool_and(NOT regexp_matches((s->>'Action'), '\*') AND NOT regexp_matches((s->>'Resource'), 'arn:aws:s3:::\*')
                         AND ((s->>'Resource') <> '*' OR (s->'Condition') IS NOT NULL)) FROM policy))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
