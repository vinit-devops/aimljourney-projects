-- Capacity, cost, sensitivity, migration order and memo review. The numbers you may edit are in fixtures/.
CREATE TABLE cases AS SELECT * FROM read_csv('fixtures/cases.csv');
CREATE TABLE assumptions AS SELECT * FROM read_csv('fixtures/assumptions.csv');
CREATE TABLE hours AS SELECT * FROM read_csv('fixtures/hours.csv');

-- One scenario with every assumption at its base value, plus two for each assumption: low and high.
CREATE TABLE scenarios AS
SELECT 'base' AS changed, 'base' AS level, name, base AS value FROM assumptions
UNION ALL
SELECT c.name, l.level, a.name,
       CASE WHEN a.name <> c.name THEN a.base WHEN l.level = 'low' THEN a.low ELSE a.high END
FROM assumptions c CROSS JOIN (VALUES ('low'), ('high')) l(level) CROSS JOIN assumptions a;
CREATE TABLE wide AS PIVOT scenarios ON name USING first(value) GROUP BY changed, level;

CREATE TABLE sized AS
SELECT w.changed, w.level, c."case",
       daily_users * requests_per_user * demand_multiplier AS requests_per_day,
       -- Size for the busiest hour, not for the average one.
       requests_per_day * peak.share / 3600 AS busiest_requests_per_second,
       busiest_requests_per_second * (output_tokens / output_tokens_per_second_per_gpu + input_tokens / input_tokens_per_second_per_gpu) AS busy_gpus,
       greatest(2, ceil(busy_gpus / safe_utilisation)) AS gpus, -- never fewer than two, so one can fail
       documents * chunks_per_document * 1536 * 4 / 1e9 AS index_gb, -- 1,536 numbers of 4 bytes per chunk
       30 * requests_per_day * (input_tokens * api_usd_per_million_input + output_tokens * api_usd_per_million_output) / 1e6 AS api_usd_per_month,
       gpus * gpu_usd_per_hour * 730 + operations_usd_per_month AS self_host_usd_per_month,
       CASE WHEN api_usd_per_month <= self_host_usd_per_month THEN 'buy' ELSE 'build' END AS cheaper,
       safe_utilisation, output_tokens, input_tokens, output_tokens_per_second_per_gpu AS out_speed, input_tokens_per_second_per_gpu AS in_speed
FROM wide w CROSS JOIN cases c CROSS JOIN (SELECT avg(share) AS share FROM hours) peak;
CREATE TABLE base AS FROM sized WHERE changed = 'base';

COPY (SELECT "case", round(busiest_requests_per_second, 2) AS busiest_requests_per_second, gpus::INT AS gpus, round(index_gb, 1) AS index_gb,
             round(api_usd_per_month)::INT AS api_usd_per_month, round(self_host_usd_per_month)::INT AS self_host_usd_per_month, cheaper
      FROM base ORDER BY "case") TO 'out/sizing.csv' (HEADER);

-- Which single assumption, moved within its own range, changes the build-or-buy answer?
CREATE TABLE flips AS
SELECT s."case", s.changed AS assumption, s.level, b.cheaper AS base_answer, s.cheaper AS new_answer,
       round(s.api_usd_per_month)::INT AS api_usd_per_month, round(s.self_host_usd_per_month)::INT AS self_host_usd_per_month
FROM sized s JOIN base b USING ("case") WHERE s.changed <> 'base' AND s.cheaper <> b.cheaper;
COPY (FROM flips ORDER BY "case", assumption, level) TO 'out/what_flips_the_answer.csv' (HEADER);

-- Migration: a service moves only after everything it needs.
CREATE TABLE needs AS SELECT * FROM read_csv('fixtures/services.csv');
CREATE TABLE plan AS SELECT * FROM read_csv('fixtures/plan.csv');
CREATE TABLE too_early AS
SELECT n.service, p.wave, n.depends_on, d.wave AS dependency_wave
FROM needs n LEFT JOIN plan p USING (service) LEFT JOIN plan d ON d.service = n.depends_on
WHERE n.depends_on IS NOT NULL AND coalesce(d.wave >= p.wave, true);
COPY (FROM too_early ORDER BY ALL) TO 'out/moved_too_early.csv' (HEADER);
COPY (SELECT wave, string_agg(service, ', ' ORDER BY service) AS services FROM plan GROUP BY wave ORDER BY wave) TO 'out/waves.csv' (HEADER);

-- The design memo makes claims. Compare each one with the sheet.
CREATE TABLE facts AS UNPIVOT (SELECT "case", busiest_requests_per_second, gpus::DOUBLE AS gpus, index_gb, api_usd_per_month, self_host_usd_per_month FROM base)
  ON COLUMNS(* EXCLUDE "case") INTO NAME claim VALUE sheet_value;
CREATE TABLE review AS
SELECT m."case", m.claim, m.claimed_value, round(f.sheet_value, 2) AS sheet_value,
       CASE WHEN f.sheet_value IS NULL THEN 'no such number'
            WHEN abs(m.claimed_value - f.sheet_value) <= 0.01 * f.sheet_value THEN 'supported' ELSE 'wrong' END AS verdict
FROM read_csv('fixtures/memo.csv') m LEFT JOIN facts f ON f."case" = m."case" AND f.claim = m.claim;
COPY (FROM review ORDER BY "case", claim) TO 'out/memo_review.csv' (HEADER);

-- Replay the day hour by hour. This does not reuse the peak calculated above.
CREATE TABLE replay AS
SELECT b."case", h.hour, b.requests_per_day * h.share / 3600 * (b.output_tokens / b.out_speed + b.input_tokens / b.in_speed) / b.gpus AS load, b.safe_utilisation
FROM base b CROSS JOIN hours h;
COPY (SELECT "case", arg_max(hour, load) AS busiest_hour, round(100 * max(load), 1) AS busiest_load_pct, round(100 * avg(load), 1) AS average_load_pct
      FROM replay GROUP BY "case" ORDER BY "case") TO 'out/hour_by_hour.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'the hourly shares add up to one day',
        (SELECT abs(sum(share) - 1) < 1e-9 AND count(*) = 24 FROM hours)),
    (2, 'no hour of the day exceeds the safe load',
        (SELECT bool_and(load <= safe_utilisation) FROM replay)),
    (3, 'every assumption was tried at its low and high value',
        (SELECT count(*) = 2 * (SELECT count(*) FROM assumptions) * (SELECT count(*) FROM cases) FROM sized WHERE changed <> 'base')),
    (4, 'at least one case has an answer that one assumption can flip',
        (SELECT count(*) > 0 FROM flips)),
    (5, 'no service moves before something it needs',
        (SELECT count(*) = 0 FROM too_early)),
    (6, 'every service has a wave',
        (SELECT count(*) = 0 FROM (SELECT DISTINCT service FROM needs) WHERE service NOT IN (SELECT service FROM plan))),
    (7, 'every number in the memo matches the sheet',
        (SELECT bool_and(verdict = 'supported') FROM review))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
