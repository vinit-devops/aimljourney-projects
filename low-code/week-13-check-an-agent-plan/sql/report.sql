COPY (
  SELECT v.plan, CASE WHEN missing IS NOT NULL THEN 'needs a task that does not exist: ' || missing
                      WHEN in_a_cycle IS NOT NULL THEN 'waits for itself: ' || in_a_cycle ELSE 'can run' END AS verdict,
         (SELECT max(tail) FROM tails t WHERE t.plan = v.plan) AS critical_path_minutes,
         (SELECT max({'minutes': tail, 'path': path}).path FROM tails t WHERE t.plan = v.plan) AS critical_path,
         (SELECT max(ends) FROM schedule s WHERE s.plan = v.plan) AS scheduled_minutes,
         (SELECT min(ends) FROM orders_tried o WHERE o.plan = v.plan) AS best_possible_minutes,
         (SELECT count(*) FROM orders_tried o WHERE o.plan = v.plan) AS valid_orders
  FROM verdicts v ORDER BY v.plan
) TO 'out/plans.csv' (HEADER);
COPY (FROM schedule ORDER BY plan, begins, worker) TO 'out/schedule.csv' (HEADER);
-- If this task fails, these can no longer run.
COPY (
  SELECT t.plan, t.task AS if_this_fails, coalesce(string_agg(r.task, ' ' ORDER BY r.task), 'nothing') AS these_cannot_run
  FROM tasks t JOIN runnable USING (plan) LEFT JOIN reach r ON r.plan = t.plan AND r.needs = t.task GROUP BY ALL ORDER BY ALL
) TO 'out/impact.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'a plan is called runnable exactly when some order of its tasks works',
        (SELECT bool_and((plan IN (FROM runnable)) = (plan IN (SELECT plan FROM orders_tried))) FROM verdicts)),
    (2, 'a missing task is reported by name',
        (SELECT missing = 'legal' FROM verdicts WHERE plan = 'handover')),
    (3, 'no task starts before what it needs has finished',
        (SELECT count(*) = 0 FROM schedule s JOIN needs n USING (plan, task) JOIN schedule d ON d.plan = s.plan AND d.task = n.needs WHERE s.begins < d.ends)),
    (4, 'no worker does two things at once',
        (SELECT count(*) = 0 FROM schedule a JOIN schedule b ON a.plan = b.plan AND a.worker = b.worker AND a.task < b.task AND a.begins < b.ends AND b.begins < a.ends)
        AND (SELECT max(worker) <= (SELECT n FROM workers) FROM schedule)),
    (5, 'no schedule beats the critical path or the best order found by brute force',
        (SELECT bool_and(scheduled_minutes >= critical_path_minutes AND scheduled_minutes >= best_possible_minutes) FROM read_csv('out/plans.csv') WHERE verdict = 'can run')),
    (6, 'the quick schedule is at most a quarter longer than the best one',
        (SELECT bool_and(scheduled_minutes <= 1.25 * best_possible_minutes) FROM read_csv('out/plans.csv') WHERE verdict = 'can run')),
    (7, 'every task of a runnable plan is scheduled once',
        (SELECT count(*) = count(DISTINCT plan || task) AND count(*) = (SELECT count(*) FROM tasks JOIN runnable USING (plan)) FROM schedule))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
