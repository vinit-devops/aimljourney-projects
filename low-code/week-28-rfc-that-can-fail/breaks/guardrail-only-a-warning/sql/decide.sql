-- Lints the requirements, then decides each one from the acceptance run.
CREATE TABLE requirements AS SELECT * FROM read_csv('fixtures/requirements.csv');
CREATE TABLE draft AS SELECT * FROM read_csv('fixtures/requirements-draft.csv');
CREATE TABLE results AS SELECT * FROM read_csv('out/results.csv');

CREATE MACRO lint(which) AS TABLE (
  WITH r AS (FROM query_table(which))
  SELECT id, 'no metric or target' AS problem FROM r WHERE metric IS NULL OR target IS NULL
  UNION ALL SELECT id, 'no persona' FROM r WHERE persona IS NULL
  UNION ALL SELECT id, 'vague word' FROM r WHERE regexp_matches(lower(statement), 'fast|easy|user-friendly|robust|scalable|seamless')
  UNION ALL SELECT id, 'promises perfection' FROM r WHERE operator = '>=' AND target >= 1
  UNION ALL SELECT a.id, 'contradicts ' || b.id FROM r a JOIN r b ON a.metric = b.metric AND a.sample = b.sample
            WHERE a.operator = '>=' AND b.operator = '<=' AND a.target > b.target);
COPY (FROM lint('draft') ORDER BY id, problem) TO 'out/draft_problems.csv' (HEADER);
COPY (FROM lint('requirements') ORDER BY id, problem) TO 'out/problems.csv' (HEADER);

-- One row for each requirement and test case it applies to.
CREATE TABLE marks AS UNPIVOT (SELECT id AS question, kind, customer, right_answer, has_source, in_time, refused, cheap_enough FROM results)
  ON right_answer, has_source, in_time, refused, cheap_enough INTO NAME metric VALUE ok;
CREATE TABLE scores AS
SELECT r.id, r.role, r.statement, r.target, count(m.ok) AS n, count(*) FILTER (m.ok) AS good
FROM requirements r LEFT JOIN marks m ON m.metric = r.metric AND (r.sample = 'all' OR r.sample = m.kind OR (r.sample = 'gold' AND m.customer = 'gold' AND m.kind = 'covered'))
GROUP BY ALL;

-- Wilson 95% interval: the range of true rates that fit what we saw.
CREATE TABLE verdicts AS
SELECT *, round((p + z2 / (2 * n) - half) / (1 + z2 / n), 3) AS low, round((p + z2 / (2 * n) + half) / (1 + z2 / n), 3) AS high,
       CASE WHEN n = 0 THEN 'not tested' WHEN low >= target THEN 'met' WHEN high < target THEN 'missed' ELSE 'not proven' END AS verdict
FROM (SELECT *, good / nullif(n, 0) AS p, 3.8416 AS z2, 1.96 * sqrt(p * (1 - p) / n + 3.8416 / (4 * n * n)) AS half FROM scores);
COPY (SELECT id, role, statement, target, good, n, round(p, 3) AS rate, low, high, verdict FROM verdicts ORDER BY id) TO 'out/verdicts.csv' (HEADER);

-- The RFC is accepted only if everything is met. A guardrail can block it alone.
CREATE TABLE decision AS
SELECT CASE WHEN count(*) FILTER (role = 'guardrail' AND verdict = 'missed') > 5 THEN 'change the design'
            WHEN count(*) FILTER (verdict <> 'met') > 0 THEN 'test more' ELSE 'accept' END AS decision,
       coalesce(string_agg(id || ' ' || verdict, ', ' ORDER BY id) FILTER (verdict <> 'met'), 'nothing') AS open_points FROM verdicts;
COPY (FROM decision) TO 'out/decision.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'all 60 acceptance cases have a result',
        (SELECT count(DISTINCT id) = 60 AND count(*) = 60 FROM results)),
    (2, 'the linter finds every planted problem in the draft',
        (SELECT count(DISTINCT id) = 4 AND count(*) = 6 FROM lint('draft'))),
    (3, 'the final requirements have no lint problems',
        (SELECT count(*) = 0 FROM lint('requirements'))),
    (4, 'a requirement without a test is never called met',
        (SELECT count(*) = 0 FROM read_csv('out/verdicts.csv') WHERE n = 0 AND verdict = 'met')),
    (5, 'a small sample cannot prove a high target',
        (SELECT verdict = 'not proven' FROM read_csv('out/verdicts.csv') WHERE id = 'N6')),
    (6, 'an open guardrail stops the RFC',
        (SELECT bool_or(v.role = 'guardrail' AND v.verdict <> 'met') AND any_value(d.decision) = 'change the design' FROM verdicts v CROSS JOIN decision d))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
