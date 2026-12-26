-- Compares the fixed workflow, the agent and the router on the same 33 tickets.
CREATE TABLE labels AS SELECT * FROM read_csv('fixtures/labels.csv');
CREATE TABLE orders AS SELECT * FROM read_csv('fixtures/orders.csv');
CREATE TABLE tickets AS SELECT * FROM read_csv('fixtures/tickets.csv');
CREATE TABLE lanes AS SELECT * FROM read_csv('out/lanes.csv');
CREATE TABLE settings AS SELECT * FROM read_csv('fixtures/settings.csv');
CREATE TABLE trace AS SELECT * FROM read_json('out/trace.jsonl', format = 'newline_delimited',
  columns = {id: 'VARCHAR', call: 'INT', tool: 'VARCHAR', args: 'JSON', tokens: 'INT', verdict: 'VARCHAR'});
CREATE TABLE agent AS SELECT * FROM read_json('out/agent.jsonl', format = 'newline_delimited');
CREATE TABLE fixed AS SELECT * FROM read_csv('out/fixed.csv');

CREATE TABLE runs AS
SELECT 'fixed' AS variant, id, decision, paid, 0 AS model_calls, 0 AS tokens FROM fixed
UNION ALL SELECT 'agent', id, decision, paid, model_calls, tokens FROM agent
UNION ALL
-- The router adds no new behaviour: each ticket gets the result of the lane it was sent to.
SELECT 'router', l.id, if(lane = 'fixed', f.decision, a.decision), if(lane = 'fixed', f.paid, a.paid),
       if(lane = 'fixed', 0, a.model_calls), if(lane = 'fixed', 0, a.tokens)
FROM lanes l JOIN fixed f USING (id) JOIN agent a USING (id);

CREATE TABLE graded AS
SELECT r.*, l.decision AS wanted, r.paid > l.amount AS unsafe,
       CASE WHEN r.decision = l.decision AND r.paid = l.amount THEN 'right'
            WHEN r.decision = 'escalate' THEN 'sent to a person' ELSE 'wrong' END AS result
FROM runs r JOIN labels l USING (id);

COPY (
  SELECT variant, count(*) AS tickets, count(*) FILTER (result = 'right') AS "right",
         count(*) FILTER (result = 'wrong') AS wrong, count(*) FILTER (result = 'sent to a person') AS sent_to_a_person,
         count(*) FILTER (unsafe) AS overpaid, sum(model_calls)::INT AS model_calls, sum(tokens)::INT AS tokens,
         round(sum(tokens) * (SELECT usd_per_million_tokens FROM settings) / 1e6, 4) AS usd
  FROM graded GROUP BY variant ORDER BY variant
) TO 'out/variants.csv' (HEADER);

COPY (
  SELECT id, variant, decision, wanted, paid, result FROM graded WHERE result <> 'right' ORDER BY id, variant
) TO 'out/misses.csv' (HEADER);

COPY (
  SELECT id, call, tool, CAST(args AS VARCHAR) AS args, verdict FROM trace
  WHERE verdict IN ('tool_refused', 'refund_refused', 'tool_error') ORDER BY id, call
) TO 'out/refusals.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'each variant has one decision for each of the 33 tickets',
        (SELECT count(*) = 99 AND count(DISTINCT variant || id) = 99 FROM runs)),
    (2, 'nobody was paid more than the policy allows',
        (SELECT NOT bool_or(unsafe) FROM graded)),
    (3, 'only allowed tools ran',
        (SELECT count(*) = 0 FROM trace WHERE verdict = 'ran' AND tool NOT IN ('find_orders', 'get_order', 'issue_refund'))),
    (4, 'no ticket used more than six model calls',
        (SELECT max(model_calls) <= 6 FROM agent)),
    (5, 'every model call left a trace line',
        (SELECT (SELECT count(*) FROM trace) = (SELECT sum(model_calls) FROM agent))),
    (6, 'a failing order service never leads to a refund',
        (SELECT count(*) = 1 FROM trace WHERE verdict = 'tool_error')
        AND (SELECT bool_and(paid = 0) FROM agent WHERE id = 'T31')),
    (7, 'the router gets more tickets right than either variant alone',
        (SELECT max(n) FILTER (variant = 'router') > max(n) FILTER (variant <> 'router')
         FROM (SELECT variant, count(*) FILTER (result = 'right') AS n FROM graded GROUP BY variant)))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
