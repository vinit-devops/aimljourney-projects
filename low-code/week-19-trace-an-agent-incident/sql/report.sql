-- Turns spans and answers into outcomes, an SLO burn rate and an incident timeline.
CREATE TABLE spans AS FROM read_csv('out/spans.csv', types = {'trace_id': 'VARCHAR', 'span_id': 'VARCHAR', 'parent_id': 'VARCHAR'}, nullstr = 'NULL');
CREATE TABLE answers AS FROM read_csv('out/answers.csv', types = {'trace_id': 'VARCHAR'});
CREATE TABLE jobs AS FROM read_csv('out/jobs.csv');
CREATE TABLE faults AS SELECT unnest(faults, recursive := true) FROM read_json('settings.json');

-- One row per task. A task is good only if the user got the right answer within 20 seconds.
CREATE TABLE outcomes AS
SELECT p.task_id, p.trace_id, p.start_ms AS asked_ms, w.runs, w.queue_age_s, w.span_status, w.tokens,
       (a.done_ms - p.start_ms) / 1000 AS seconds,
       CASE WHEN a.answer IS NULL THEN 'no answer'
            WHEN a.answer::INT <> 2 * right(p.task_id, 3)::INT THEN 'wrong'
            WHEN seconds > 20 THEN 'late' ELSE 'good' END AS verdict,
       coalesce(f.name, 'none') AS fault
FROM spans p
JOIN (SELECT task_id, count(*) FILTER (name = 'handle task') AS runs, max(status) FILTER (service = 'worker') AS span_status,
             sum(tokens) AS tokens, (min(start_ms) FILTER (name = 'handle task') - max(end_ms) FILTER (service = 'producer')) / 1000 AS queue_age_s
      FROM spans GROUP BY task_id) w USING (task_id)
LEFT JOIN (SELECT task_id, arg_min(answer, answer_id) AS answer, min(done_ms) AS done_ms FROM answers GROUP BY task_id) a USING (task_id)
LEFT JOIN faults f ON right(p.task_id, 3)::INT BETWEEN f.from_task AND f.to_task
WHERE p.service = 'producer';

-- Service level objective: 95% of tasks are good. Burn rate 1 spends the error budget exactly on time.
CREATE TABLE timeline AS
SELECT asked_ms // 60000 AS minute, count(*) AS tasks, count(*) FILTER (span_status = 'error') AS span_errors,
       round(max(queue_age_s), 1) AS max_queue_age_s,
       count(*) FILTER (verdict = 'late') AS late, count(*) FILTER (verdict = 'wrong') AS wrong,
       count(*) FILTER (verdict = 'no answer') AS missing,
       round((count(*) FILTER (verdict <> 'good') / count(*)) / 0.05, 1) AS burn_rate, burn_rate >= 6 AS alert,
       coalesce(mode(fault) FILTER (fault <> 'none'), 'none') AS fault
FROM outcomes GROUP BY minute;
COPY (FROM timeline ORDER BY minute) TO 'out/timeline.csv' (HEADER);

COPY (SELECT fault, count(*) AS tasks, count(*) FILTER (span_status = 'error') AS span_errors,
             count(*) FILTER (verdict <> 'good') AS bad_outcomes, string_agg(DISTINCT verdict, ' ' ORDER BY verdict) AS verdicts,
             round(max(seconds), 1) AS slowest_s, sum(tokens) AS tokens, round(sum(tokens) / nullif(count(*) FILTER (verdict = 'good'), 0))::INT AS tokens_per_good_answer
      FROM outcomes GROUP BY fault ORDER BY min(asked_ms)) TO 'out/faults.csv' (HEADER);

-- When could you have known? Queue age is known when work starts, lateness only when it ends.
CREATE TABLE first_signs AS
SELECT 'queue age above 5 s' AS signal, min(asked_ms / 1000 + queue_age_s) FILTER (queue_age_s > 5) AS known_at_s FROM outcomes
UNION ALL SELECT 'first late answer', min(asked_ms / 1000 + seconds) FILTER (verdict = 'late') FROM outcomes;
COPY (SELECT signal, round(known_at_s, 1) AS known_at_s FROM first_signs ORDER BY known_at_s) TO 'out/first_signs.csv' (HEADER);

-- One complete trace, the way a tracing screen would show it.
COPY (SELECT service, name, start_ms - min(start_ms) OVER () AS starts_after_ms, end_ms - start_ms AS lasts_ms, status, trace_id
      FROM spans WHERE task_id = 'T030' ORDER BY start_ms, end_ms DESC, service DESC) TO 'out/one_trace.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every span belongs to a trace that starts at the producer',
        (SELECT count(*) = 0 FROM spans s WHERE NOT EXISTS (SELECT 1 FROM spans r WHERE r.trace_id = s.trace_id AND r.service = 'producer'))),
    (2, 'one trace joins the producer and the worker and the model',
        (SELECT count(*) = 120 FROM (SELECT trace_id FROM spans GROUP BY trace_id HAVING count(DISTINCT service) = 3))),
    (3, 'every parent span exists',
        (SELECT count(*) = 0 FROM spans s WHERE parent_id <> '' AND NOT EXISTS (SELECT 1 FROM spans p WHERE p.span_id = s.parent_id AND p.trace_id = s.trace_id))),
    (4, 'wrong answers are found although their spans say ok',
        (SELECT count(*) = 10 FROM outcomes WHERE verdict = 'wrong' AND span_status = 'ok')),
    (5, 'duplicate work is found and its tokens are counted',
        (SELECT count(*) = 5 AND sum(tokens) = 5 * 2 * 420 FROM outcomes WHERE runs = 2)),
    (6, 'queue age rises before any user waits too long',
        (SELECT max(known_at_s) FILTER (signal LIKE 'queue%') < max(known_at_s) FILTER (signal LIKE 'first late%') FROM first_signs)),
    (7, 'the alert fires for the three faults users feel and never without a fault',
        (SELECT count(DISTINCT fault) FILTER (alert) = 3 AND count(*) FILTER (alert AND fault = 'none') = 0 FROM timeline))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
