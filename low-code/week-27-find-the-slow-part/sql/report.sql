-- Turns raw timestamps into latencies, blames a cause for each variant and runs the checks.
CREATE TABLE requests AS SELECT * FROM read_csv('out/requests.csv');
CREATE TABLE counts AS SELECT * FROM read_csv('out/counts.csv');
CREATE TABLE budget AS SELECT * FROM read_csv('fixtures/budget.csv');

-- These numbers come from your computer, so they differ on every run.
CREATE TABLE measured AS
SELECT variant, round(median(first_token_ms - planned_ms)) AS median_first_token_ms,
       round(quantile_cont(first_token_ms - planned_ms, 0.95)) AS p95_first_token_ms,
       round(median(last_token_ms - first_token_ms) FILTER (NOT left_early)) AS median_rest_of_reply_ms,
       round(max(started_ms - planned_ms)) AS latest_start_ms
FROM requests GROUP BY variant;
COPY (FROM measured ORDER BY p95_first_token_ms DESC) TO 'out/measured-here.csv' (HEADER);

-- These counts are the same on every computer.
CREATE TABLE work AS
SELECT variant, bytes_copied > 3 * tokens_made * 400 AS copies_too_much, tokens_after_leaving > 40 AS works_for_nobody, finished, "left"
FROM counts;
COPY (SELECT w.variant, m.p95_first_token_ms > b.limit_ms AS first_token_too_late, w.copies_too_much, w.works_for_nobody, w.finished, w."left"
      FROM work w JOIN measured m USING (variant) CROSS JOIN budget b WHERE b.stage = 'p95 first token' ORDER BY variant) TO 'out/diagnosis.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every variant received the same requests',
        (SELECT count(DISTINCT n) = 1 FROM (SELECT count(*) AS n FROM requests GROUP BY variant))),
    (2, 'requests start on time even when the server is slow',
        (SELECT max(latest_start_ms) < 150 FROM measured)),
    (3, 'the blocking step makes the first token late',
        (SELECT (SELECT p95_first_token_ms FROM measured WHERE variant = 'as found') > 2 * (SELECT p95_first_token_ms FROM measured WHERE variant = 'fix prepare'))),
    (4, 'rebuilding the reply copies far more bytes than it sends',
        (SELECT (SELECT bytes_copied / tokens_made FROM counts WHERE variant = 'as found') > 3 * (SELECT bytes_copied / tokens_made FROM counts WHERE variant = 'fix buffer'))),
    (5, 'work stops when the user leaves',
        (SELECT tokens_after_leaving <= 2 * "left" FROM counts WHERE variant = 'all fixed')),
    (6, 'the fixed server meets its latency budget',
        (SELECT p95_first_token_ms <= (SELECT limit_ms FROM budget WHERE stage = 'p95 first token') FROM measured WHERE variant = 'all fixed')),
    (7, 'each fix alone leaves another problem',
        (SELECT bool_and(first_token_too_late OR copies_too_much OR works_for_nobody) FROM read_csv('out/diagnosis.csv') WHERE variant <> 'all fixed'))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
