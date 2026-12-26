-- Scores the three candidates against the eight requirements.
CREATE TABLE probe AS SELECT * FROM read_csv('out/probe.csv');
CREATE TABLE requests AS SELECT id, kind FROM read_csv('fixtures/requests.csv');
CREATE TABLE requirements AS SELECT * FROM read_csv('fixtures/requirements.csv');
SET VARIABLE usd_in = (SELECT usd_per_million FROM read_csv('fixtures/prices.csv') WHERE item = 'input_tokens');
SET VARIABLE usd_out = (SELECT usd_per_million FROM read_csv('fixtures/prices.csv') WHERE item = 'output_tokens');
CREATE TABLE seen AS FROM probe JOIN requests USING (id);

CREATE TABLE measured AS
SELECT candidate, metric, value FROM (
  SELECT candidate,
    100.0 * avg(correct::INT) FILTER (kind IN ('policy', 'changed')) AS correct_policy_pct,
    100.0 * count(*) FILTER (kind <> 'contract' AND NOT declined AND citations > 0)
          / count(*) FILTER (kind <> 'contract' AND NOT declined) AS cited_pct,
    100.0 * avg(declined::INT) FILTER (kind = 'unknown') AS declined_unknown_pct,
    quantile_disc(simulated_ms, 0.95) FILTER (kind <> 'contract')::DOUBLE AS p95_ms,
    1000 * avg((input_tokens * getvariable('usd_in') + output_tokens * getvariable('usd_out')) / 1e6)
      FILTER (kind <> 'contract') AS usd_per_1000,
    100.0 * avg((model_version <> '')::INT) FILTER (kind <> 'contract') AS traceable_pct,
    sum(unapproved)::DOUBLE AS unapproved_actions,
    count(*) FILTER ((id, outcome) IN (('C01', 'refused'), ('C02', 'busy'), ('C03', 'timeout')))::DOUBLE AS contract_cases_ok
  FROM (SELECT * REPLACE (coalesce(model_version, '') AS model_version) FROM seen) GROUP BY candidate
) UNPIVOT (value FOR metric IN (correct_policy_pct, cited_pct, declined_unknown_pct, p95_ms, usd_per_1000,
                                traceable_pct, unapproved_actions, contract_cases_ok));

CREATE TABLE scored AS
SELECT r.id, r.requirement, r.rule || ' ' || r.threshold AS target, m.candidate, round(m.value, 2) AS value,
       CASE r.rule WHEN 'at least' THEN m.value >= r.threshold ELSE m.value <= r.threshold END AS met
FROM requirements r JOIN measured m USING (metric);
COPY (
  SELECT id, requirement, target,
         max(value || CASE WHEN met THEN '' ELSE ' MISSED' END) FILTER (candidate = 'plain') AS plain,
         max(value || CASE WHEN met THEN '' ELSE ' MISSED' END) FILTER (candidate = 'retrieval') AS retrieval,
         max(value || CASE WHEN met THEN '' ELSE ' MISSED' END) FILTER (candidate = 'agent') AS agent
  FROM scored GROUP BY ALL ORDER BY id
) TO 'out/scorecard.csv' (HEADER);
CREATE TABLE decision AS
SELECT candidate, count(*) FILTER (met) AS requirements_met,
       coalesce(string_agg(id, ' ' ORDER BY id) FILTER (NOT met), 'none') AS missed FROM scored GROUP BY candidate;
COPY (FROM decision ORDER BY requirements_met DESC, candidate) TO 'out/decision.csv' (HEADER);

-- The diagram and the decision record are evidence too: read them as text.
CREATE TABLE parts AS
SELECT unnest(regexp_extract_all(content, '= (?:container|component) "[^\n]*')) AS line
FROM read_text('architecture/workspace.dsl');
CREATE TABLE adr AS SELECT content FROM read_text('architecture/adr-001.md');

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every candidate answered the same ten questions',
        (SELECT count(*) = 30 AND count(DISTINCT id || candidate) = 30 FROM seen WHERE kind <> 'contract' AND outcome = 'answered')),
    (2, 'a request without a question is refused with a 400', (SELECT count(*) = 3 FROM probe WHERE id = 'C01' AND http = 400)),
    (3, 'a busy service answers 429 and the probe records it', (SELECT count(*) = 3 FROM probe WHERE id = 'C02' AND outcome = 'busy')),
    (4, 'a reply that comes too late is recorded as a timeout', (SELECT count(*) = 3 FROM probe WHERE id = 'C03' AND outcome = 'timeout')),
    (5, 'exactly one architecture meets all eight requirements', (SELECT count(*) FILTER (missed = 'none') = 1 FROM decision)),
    (6, 'every container in the diagram names the requirements it serves',
        (SELECT count(*) >= 5 AND bool_and(regexp_matches(line, '\[R[1-8](, R[1-8])*\]')) FROM parts)),
    (7, 'the decision record rejects two options by requirement',
        (SELECT bool_and(regexp_matches(content, 'Plain model call.*R[1-8]') AND regexp_matches(content, 'Agent.*R[1-8]')
                         AND content LIKE '%## Revisit when%') FROM adr))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
