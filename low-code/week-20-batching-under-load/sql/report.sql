-- Latency, memory and cost for each scenario. TTFT = time to first token. TPOT = time per later token.
CREATE TABLE settings AS FROM read_json('settings.json');
CREATE TABLE requests AS FROM read_csv('out/requests.csv');
CREATE TABLE summary AS
SELECT scenario,
       round(quantile_disc(first - arrival, 0.50))::INT AS p50_ttft_ms,
       round(quantile_disc(first - arrival, 0.95))::INT AS p95_ttft_ms,
       round(avg((done - first) / (output - 1)), 1) AS mean_tpot_ms,
       round(max(longest_gap))::INT AS worst_pause_ms,
       sum(restarts)::INT AS restarts, sum(wasted_tokens)::INT AS wasted_tokens,
       count(*) FILTER (done - arrival <= (SELECT give_up_after_ms FROM settings)) AS in_time,
       round(any_value(end_ms) / 3600000 * (SELECT usd_per_hour FROM settings), 5) AS gpu_usd,
       round(1000 * any_value(end_ms) / 3600000 * (SELECT usd_per_hour FROM settings) / nullif(in_time, 0), 3) AS usd_per_1000_useful
FROM requests GROUP BY scenario;
COPY (SELECT s.* FROM summary s JOIN (SELECT scenario, row_number() OVER () AS n FROM read_csv('scenarios.csv')) USING (scenario) ORDER BY n)
TO 'out/summary.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every request finishes in every scenario',
        (SELECT count(*) = 80 * (SELECT count(*) FROM read_csv('scenarios.csv')) AND bool_and(done >= first AND first > arrival) FROM requests)),
    (2, 'under load continuous batching gives a lower p95 time to first token',
        ((SELECT p95_ttft_ms FROM summary WHERE scenario = 'busy-continuous') < (SELECT p95_ttft_ms FROM summary WHERE scenario = 'busy-static'))),
    (3, 'when calm both kinds of batching give nearly the same time to first token',
        (abs((SELECT p50_ttft_ms FROM summary WHERE scenario = 'calm-continuous') - (SELECT p50_ttft_ms FROM summary WHERE scenario = 'calm-static')) < 50)),
    (4, 'too little memory causes restarts and wasted tokens',
        ((SELECT restarts FROM summary WHERE scenario = 'tight-memory') > 0 AND (SELECT wasted_tokens FROM summary WHERE scenario = 'tight-memory') > 0 AND (SELECT restarts FROM summary WHERE scenario = 'busy-continuous') = 0)),
    (5, 'reading prompts in chunks shortens the longest pause between tokens',
        ((SELECT worst_pause_ms FROM summary WHERE scenario = 'long-prompts-chunked') < (SELECT worst_pause_ms FROM summary WHERE scenario = 'long-prompts'))),
    (6, 'cost counts only requests that finished before the user gave up',
        (SELECT bool_and(CASE WHEN in_time = 0 THEN usd_per_1000_useful IS NULL ELSE abs(usd_per_1000_useful - 1000 * gpu_usd / in_time) < 0.01 END) FROM summary))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
