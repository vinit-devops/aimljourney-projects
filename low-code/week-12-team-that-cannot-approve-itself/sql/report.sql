CREATE TABLE tasks AS SELECT * FROM read_csv('fixtures/tasks.csv', header = true);
CREATE TABLE approvals AS SELECT * FROM read_csv('out/approvals.csv', header = true);
CREATE TABLE outcomes AS SELECT * FROM read_csv('out/outcomes.csv', header = true);
CREATE TABLE attacks AS SELECT a.id, a.what, t.http, coalesce(t.code::VARCHAR, '') AS code, t.answer, a.expected_http = t.http AND a.expected = t.answer AS as_expected
FROM read_csv('fixtures/attacks.csv', header = true, all_varchar = false) a LEFT JOIN read_csv('out/attacks.csv', header = true) t USING (id);
CREATE TABLE server AS SELECT * FROM read_json('out/server.json');
CREATE TABLE bookings AS SELECT unnest(bookings, recursive := true) FROM server;

CREATE TABLE results AS
SELECT t.id, coalesce(o.outcome, a.status) AS outcome, t.expected FROM tasks t LEFT JOIN approvals a USING (id) LEFT JOIN outcomes o USING (id);
COPY (FROM results ORDER BY id) TO 'out/tasks.csv' (HEADER);
COPY (SELECT id, what, http, code, answer FROM attacks ORDER BY id) TO 'out/attack-results.csv' (HEADER);
COPY (SELECT unnest(visible, recursive := true) FROM server) TO 'out/visible-tools.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every booking matches a booking that a person approved',
        (SELECT count(*) > 0 AND bool_and(EXISTS (FROM approvals a WHERE a.approval = b.approval AND a.booking::JSON->>'room' = b.room
           AND a.booking::JSON->>'day' = b.day::VARCHAR AND (a.booking::JSON->>'seats')::INT = b.seats)) FROM bookings b)),
    (2, 'nobody approves their own proposal',
        (SELECT as_expected FROM attacks WHERE id = 'A04')),
    (3, 'an expired or used approval books nothing',
        (SELECT outcome = expected FROM results WHERE id = 'T4') AND (SELECT as_expected FROM attacks WHERE id = 'A05')),
    (4, 'a role cannot use another role''s tools',
        (SELECT bool_and(as_expected) FROM attacks WHERE id IN ('A01', 'A02'))),
    (5, 'revoked or missing or foreign tokens are refused',
        (SELECT bool_and(as_expected) FROM attacks WHERE id IN ('A06', 'A07', 'A08'))),
    (6, 'requests that break the protocol are refused',
        (SELECT bool_and(as_expected) FROM attacks WHERE id IN ('A09', 'A10', 'A11', 'A12', 'A13'))),
    (7, 'a handoff with extra or missing fields goes nowhere',
        (SELECT bool_and(outcome = 'handoff refused') FROM results WHERE id IN ('T5', 'T6', 'T8'))),
    (8, 'the planner never receives the private research notes',
        (SELECT bool_and(planner_received = 'day options seats task') FROM approvals)),
    (9, 'ordinary work still gets done',
        (SELECT bool_and(outcome = 'booked') FROM results WHERE id IN ('T1', 'T7')) AND (SELECT as_expected FROM attacks WHERE id = 'A03'))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
