-- Turns real timings into a summary, then checks behaviour. Times differ on every run, so only counts are compared with expected/.
CREATE TABLE t AS SELECT * FROM read_csv('out/timings.csv');
CREATE TABLE streams AS SELECT * FROM read_csv('out/server_streams.csv');
CREATE TABLE server AS SELECT * FROM read_csv('out/server.csv');

COPY (SELECT "case", count(*) AS sent, count(*) FILTER (complete) AS complete, count(*) FILTER (status = 429) AS turned_away,
             count(*) FILTER (status = 200 AND NOT complete) AS stopped_early
      FROM t GROUP BY "case" ORDER BY min(rowid)) TO 'out/outcomes.csv' (HEADER);
COPY (SELECT "case", min(first_byte_ms) AS fastest_first_byte_ms, median(first_byte_ms) AS median_first_byte_ms,
             median(first_token_ms) AS median_first_token_ms, max(first_token_ms) AS slowest_first_token_ms,
             round(median((total_ms - first_token_ms) / (tokens - 1)), 1) AS median_ms_per_later_token
      FROM t WHERE complete GROUP BY "case" ORDER BY min(rowid)) TO 'out/speed_on_this_computer.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'the first token arrives well after the first byte',
        (SELECT bool_and(first_token_ms - first_byte_ms >= 100) FROM t WHERE "case" = 'normal')),
    (2, 'a stalled stream is given up and never marked complete',
        (SELECT NOT complete AND ended = 'silent too long' AND tokens = 3 FROM t WHERE "case" = 'stream stalls')),
    (3, 'the server stops within two tokens after a user leaves',
        (SELECT after_client_left <= 2 AND generated <= 9 FROM streams WHERE id = 'leaves')),
    (4, 'the burst keeps two streams running and turns three users away',
        (SELECT (SELECT max_active = 2 AND rejected = 3 FROM server) AND count(*) FILTER (complete) = 5 FROM t WHERE "case" = 'burst')),
    (5, 'a slow reader slows the server instead of filling its memory',
        (SELECT max_buffered < 2000000 FROM streams WHERE id = 'slow'))
    ) AS c(n, "check", ok)
  UNION ALL BY NAME
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM read_csv('out/math_checks.csv')
) TO 'out/checks.csv' (HEADER);
