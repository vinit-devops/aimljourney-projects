COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every candidate is compared with the baseline on the same 120 cases',
        (SELECT count(*) = 3 AND min(n) = 120 AND max(n) = 120 FROM (SELECT variant, count(DISTINCT id) AS n FROM pairs GROUP BY variant))),
    (2, 'the judge agrees with people well enough to be used',
        (SELECT kappa >= 0.60 FROM judge)),
    (3, 'a harmless change passes',
        (SELECT decision = 'pass' FROM decisions WHERE variant = 'reworded-prompt')),
    (4, 'a regression hidden in one group is blocked',
        (SELECT decision = 'block' FROM decisions WHERE variant = 'cheaper-model')),
    (5, 'a result that proves nothing is held and not passed',
        (SELECT decision = 'hold' FROM decisions WHERE variant = 'new-planner')),
    (6, 'a run with the right answer and a forbidden tool fails',
        (SELECT count(*) > 0 FROM graded g JOIN runs r USING (variant, id) JOIN cases c USING (id)
         WHERE g.reason = 'used a forbidden tool' AND r.answer = c.answer)),
    (7, 'every pass rate lies inside its own interval',
        (SELECT bool_and(rate BETWEEN low AND high) AND count(*) = 12 FROM read_csv('out/rates.csv')))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
