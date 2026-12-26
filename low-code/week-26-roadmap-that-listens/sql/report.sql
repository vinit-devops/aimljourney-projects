-- Checks the board's decisions and fits the continued work into the team.
CREATE TABLE board AS SELECT * FROM read_csv('out/board.csv');
CREATE TABLE decisions AS SELECT * FROM read_csv('out/decisions.csv');
CREATE TABLE forecast AS SELECT * FROM read_csv('out/forecast.csv');
CREATE TABLE work AS SELECT * FROM read_csv('fixtures/initiatives.csv');
COPY (SELECT d.id, b.name, d.decision, d.reason, b.chance_to_pay_back FROM decisions d JOIN board b USING (id) ORDER BY d.id) TO 'out/minutes.csv' (HEADER);

COPY (SELECT p.id, p.chance_to_pay_back AS from_the_plan, e.chance_to_pay_back AS after_six_weeks,
             round(100.0 * (e.p90 - e.p10) / (p.p90 - p.p10))::INT AS range_left_pct
      FROM forecast p JOIN forecast e ON p.id = e.id AND p.basis = 'plan' AND e.basis = 'evidence' ORDER BY p.id) TO 'out/what_we_learned.csv' (HEADER);

-- 45 people-weeks this quarter. Best value still ahead for each remaining dollar goes first.
CREATE TABLE queue AS
SELECT d.id, w.remaining_people_weeks, sum(w.remaining_people_weeks) OVER (ORDER BY b.value_still_ahead / b.remaining_cost_usd DESC, d.id) AS used_so_far
FROM decisions d JOIN board b USING (id) JOIN work w USING (id) WHERE d.decision = 'continue';
CREATE TABLE schedule AS SELECT *, CASE WHEN used_so_far <= 45 THEN 'this quarter' ELSE 'next quarter' END AS starts FROM queue;
COPY (FROM schedule ORDER BY used_so_far) TO 'out/schedule.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every initiative has one decision with a reason',
        (SELECT count(*) = (SELECT count(*) FROM board) AND count(DISTINCT id) = count(*) AND bool_and(length(reason) > 5) FROM decisions)),
    (2, 'nothing continues without an owner and a runbook',
        (SELECT count(*) = 0 FROM decisions JOIN board USING (id) WHERE decision = 'continue' AND (coalesce(owner, '') = '' OR runbook <> 'written'))),
    (3, 'no high risk continues without its control',
        (SELECT count(*) = 0 FROM decisions JOIN board USING (id) WHERE decision = 'continue' AND risk = 'high' AND control <> 'in place')),
    (4, 'nothing continues that will probably not pay back',
        (SELECT count(*) = 0 FROM decisions JOIN board USING (id) WHERE decision = 'continue' AND chance_to_pay_back < 0.5)),
    (5, 'six weeks of use narrowed every forecast',
        (SELECT bool_and(range_left_pct < 100) FROM read_csv('out/what_we_learned.csv'))),
    (6, 'evidence turned at least one likely success into a likely failure',
        (SELECT count(*) > 0 FROM read_csv('out/what_we_learned.csv') WHERE from_the_plan >= 0.5 AND after_six_weeks < 0.5)),
    (7, 'the work for this quarter fits the team',
        (SELECT coalesce(sum(remaining_people_weeks), 0) BETWEEN 1 AND 45 FROM schedule WHERE starts = 'this quarter'))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
