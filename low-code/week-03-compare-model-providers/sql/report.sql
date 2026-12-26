-- Turns the raw answers from n8n into a paired comparison, a routing rule and the lab's checks.
CREATE TABLE answers AS SELECT * FROM read_csv('out/answers.csv', all_varchar = false);
CREATE TABLE labels AS SELECT * FROM read_csv('fixtures/labels.csv');
CREATE TABLE tickets AS SELECT * FROM read_csv('fixtures/tickets.csv');
CREATE TABLE prices AS SELECT * FROM read_csv('fixtures/prices.csv');

-- One row per ticket and provider. A valid answer with the wrong category is a semantic error.
CREATE TABLE graded AS
SELECT a.id, a.provider, a.attempts, l.category AS truth, t.kind, a.simulated_ms, a.category AS answered,
       CASE WHEN a.outcome <> 'valid' THEN a.outcome
            WHEN a.category = l.category THEN 'correct' ELSE 'semantic' END AS result,
       (a.input_tokens * p.usd_per_million_input + a.output_tokens * p.usd_per_million_output) / 1e6 AS usd
FROM answers a JOIN labels l USING (id) JOIN tickets t USING (id) JOIN prices p USING (provider);

CREATE TABLE summary AS
SELECT provider, count(*) AS tickets, count(*) FILTER (result = 'correct') AS correct,
       round(100.0 * count(*) FILTER (result = 'correct') / count(*), 1) AS correct_pct,
       count(*) FILTER (attempts = 2) AS repairs_tried,
       count(*) FILTER (attempts = 2 AND result IN ('correct', 'semantic')) AS repairs_worked,
       round(1000 * sum(usd) / count(*) FILTER (result = 'correct'), 4) AS usd_per_1000_correct,
       round(median(simulated_ms))::INT AS median_simulated_ms
FROM graded GROUP BY provider;
COPY (FROM summary ORDER BY provider) TO 'out/providers.csv' (HEADER);

COPY (SELECT provider, result AS error, count(*) AS tickets, string_agg(id, ' ' ORDER BY id) AS ids
      FROM graded WHERE result <> 'correct' GROUP BY ALL ORDER BY provider, error) TO 'out/errors.csv' (HEADER);

-- Paired: on the same ticket, who was right when the other was wrong?
CREATE TABLE paired AS
SELECT x.provider AS a, y.provider AS b,
       count(*) FILTER (x.result = 'correct' AND y.result = 'correct') AS both_right,
       count(*) FILTER (x.result = 'correct' AND y.result <> 'correct') AS only_a,
       count(*) FILTER (x.result <> 'correct' AND y.result = 'correct') AS only_b,
       count(*) FILTER (x.result <> 'correct' AND y.result <> 'correct') AS both_wrong
FROM graded x JOIN graded y ON x.id = y.id AND x.provider < y.provider GROUP BY ALL;
COPY (FROM paired ORDER BY a, b) TO 'out/paired.csv' (HEADER);

-- Routing rule: for each kind of ticket, the cheapest provider that gets at least 80% right.
-- The threshold is a product decision. Change it here and run the lab again.
CREATE TABLE by_kind AS
SELECT kind, provider, avg((result = 'correct')::INT) AS share, sum(usd) AS usd FROM graded GROUP BY ALL;
CREATE TABLE routing AS
SELECT kind, coalesce(arg_min(provider, usd) FILTER (share >= 0.80), 'person') AS route,
       string_agg(provider || ' ' || round(100 * share)::INT || '%', ', ' ORDER BY provider) AS evidence
FROM by_kind GROUP BY kind;
COPY (FROM routing ORDER BY kind) TO 'out/routing.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every provider has exactly one row for each of the 36 tickets',
        (SELECT count(*) = 108 AND count(DISTINCT id || provider) = 108 FROM answers)),
    (2, 'accepted answers use only categories from the schema',
        (SELECT bool_and(category IN ('billing', 'access', 'bug', 'howto')) FROM answers WHERE outcome = 'valid')),
    (3, 'broken answers get one repair attempt and nothing else does',
        (SELECT max(attempts) = 2 AND bool_and(attempts = 1) FILTER (outcome IN ('refusal', 'rate_limit', 'timeout')) FROM answers)),
    (4, 'at least half of the repairs give a usable answer',
        (SELECT sum(repairs_worked) * 2 >= sum(repairs_tried) FROM summary)),
    (5, 'correct answers plus classified errors add up to all tickets',
        (SELECT (SELECT sum(tickets) FROM read_csv('out/errors.csv')) + (SELECT sum(correct) FROM summary) = 108)),
    (6, 'timeouts and rate limits and refusals are all seen',
        (SELECT count(DISTINCT outcome) = 3 FROM answers WHERE outcome IN ('timeout', 'rate_limit', 'refusal'))),
    (7, 'clear and mixed tickets go to different providers',
        (SELECT count(DISTINCT route) = 2 FROM routing))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
