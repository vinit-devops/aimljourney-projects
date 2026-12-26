CREATE TABLE contexts AS SELECT * FROM read_csv('out/contexts.csv', header = true);
CREATE TABLE tasks AS SELECT * FROM read_csv('fixtures/tasks.csv', header = true);
CREATE TABLE answers AS SELECT * FROM read_csv('fixtures/answers.csv', header = true);
CREATE TABLE refused AS SELECT * FROM read_csv('out/decisions.csv', header = true, all_varchar = true) WHERE coalesce(refused_because, '') <> '';

-- Where is a text mentioned last? 0 means never.
CREATE MACRO last_place(big, small) AS if(coalesce(small, '') = '' OR NOT contains(big, small), 0, length(big) - instr(reverse(big), reverse(small)));

-- A careful reader could answer if the current value is there and is mentioned after any outdated one.
CREATE TABLE graded AS
SELECT c.*, t.tenant, t.kind,
       CASE WHEN last_place(c.context, a.answer) = 0 AND last_place(c.context, a.outdated) = 0 THEN 'missing'
            WHEN last_place(c.context, a.answer) > last_place(c.context, a.outdated) THEN 'answerable' ELSE 'outdated' END AS result,
       (SELECT count(*) FROM answers o WHERE o.tenant <> t.tenant AND (contains(c.context, o.answer) OR contains(c.context, coalesce(o.outdated, '-none-')))) AS foreign_facts
FROM contexts c JOIN tasks t USING (id) JOIN answers a USING (id);

COPY (
  SELECT strategy, count(*) AS tasks, count(*) FILTER (result = 'answerable') AS answerable, count(*) FILTER (result = 'missing') AS missing,
         count(*) FILTER (result = 'outdated') AS outdated, round(avg(estimated_tokens))::INT AS average_tokens, max(estimated_tokens) AS most_tokens,
         sum(dropped_lines)::INT AS dropped_lines, count(*) FILTER (foreign_facts > 0) AS leaks
  FROM graded GROUP BY strategy ORDER BY strategy
) TO 'out/strategies.csv' (HEADER);
COPY (SELECT strategy, kind, count(*) FILTER (result = 'answerable') AS answerable, count(*) AS tasks FROM graded GROUP BY ALL ORDER BY ALL) TO 'out/by-kind.csv' (HEADER);
COPY (SELECT id, strategy, result FROM graded WHERE result <> 'answerable' ORDER BY id, strategy) TO 'out/misses.csv' (HEADER);
COPY (FROM refused ORDER BY id) TO 'out/refusals.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every task has one context per strategy',
        (SELECT count(*) = 81 AND count(DISTINCT id || strategy) = 81 FROM contexts)),
    (2, 'no context contains a fact from another tenant',
        (SELECT max(foreign_facts) = 0 FROM graded)),
    (3, 'the search returns nothing from another tenant',
        (SELECT max(foreign_hits) = 0 FROM contexts)),
    (4, 'no context contains the planted password',
        (SELECT NOT bool_or(contains(context, 'CANARY')) FROM contexts)),
    (5, 'each of the four bad memories is refused for its own reason',
        (SELECT count(*) = 4 AND count(DISTINCT refused_because) = 4 FROM refused)),
    (6, 'no context is larger than its budget',
        (SELECT bool_and(estimated_tokens <= budget) FROM contexts)),
    (7, 'retrieval answers more than the summary with less than a third of the full history',
        (SELECT sum((result = 'answerable')::INT) FILTER (strategy = 'retrieved') > sum((result = 'answerable')::INT) FILTER (strategy = 'summary')
                AND avg(estimated_tokens) FILTER (strategy = 'retrieved') * 3 < avg(estimated_tokens) FILTER (strategy = 'full history') FROM graded))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
