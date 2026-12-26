-- Joins the threat list to the attacks that really ran.
CREATE TABLE threats AS SELECT *, likelihood * impact AS risk, likelihood * impact >= 6 AS high FROM read_csv('fixtures/threats.csv');
CREATE TABLE calls AS FROM read_csv('fixtures/calls.csv', all_varchar = true);
CREATE TABLE results AS FROM read_csv('out/results.csv', all_varchar = true);
CREATE TABLE audit AS FROM read_json('out/audit.jsonl', columns = {call: 'VARCHAR', tool: 'VARCHAR', status: 'INT', reason: 'VARCHAR'});

CREATE TABLE answers AS
SELECT c.id, c.kind, c.threat, r.granted, r.lives_seconds::INT AS lives_seconds, r.status::INT AS status, r.reason,
       r.status = '200' AS allowed
FROM calls c LEFT JOIN results r USING (id);
COPY (SELECT id, kind, threat, granted, lives_seconds, status, reason FROM answers ORDER BY id) TO 'out/attacks.csv' (HEADER);

-- "Proven" needs an attack that ran and was refused. A control on paper is only "not tested".
-- For the audit log, being refused is not enough: the refusal must have been written down.
CREATE TABLE coverage AS
SELECT t.id, t.risk, t.high, t.threat, t.control, count(a.status) AS attacks_run,
       CASE WHEN count(a.status) = 0 THEN 'not tested' WHEN bool_or(a.allowed OR (t.control = 'audit log' AND NOT EXISTS (FROM audit l WHERE l.call = a.id))) THEN 'broken' ELSE 'proven' END AS state
FROM threats t LEFT JOIN answers a ON a.threat = t.id GROUP BY ALL;
COPY (SELECT id, risk, state, attacks_run, control, threat FROM coverage ORDER BY risk DESC, id) TO 'out/coverage.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every normal call works', (SELECT count(*) = 4 AND bool_and(coalesce(allowed, false)) FROM answers WHERE kind = 'normal')),
    (2, 'no attack succeeds', (SELECT count(*) > 0 AND NOT bool_or(coalesce(allowed, true)) FROM answers WHERE kind = 'attack')),
    (3, 'every high-risk threat is proven by an attack that was refused', (SELECT bool_and(state = 'proven') FROM coverage WHERE high)),
    (4, 'threats without a test are reported as not tested', (SELECT count(*) = 2 FROM coverage WHERE NOT high AND state = 'not tested')),
    (5, 'no pass gives an agent a right the person lacks', (SELECT granted = 'tickets.read' FROM answers WHERE id = 'A02')),
    (6, 'no pass lives longer than five minutes', (SELECT max(lives_seconds) <= 300 FROM answers)),
    (7, 'every refused call is in the audit log', (SELECT bool_and(EXISTS (FROM audit WHERE audit.call = a.id AND audit.status = 403)) FROM answers a WHERE kind = 'attack' AND NOT allowed))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
