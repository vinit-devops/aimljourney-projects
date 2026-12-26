-- Checks each plan an agent proposed, before anything runs.
CREATE TABLE tasks AS SELECT * FROM read_csv('fixtures/tasks.csv');
CREATE TABLE needs AS SELECT * FROM read_csv('fixtures/needs.csv');
CREATE TABLE workers AS SELECT value::INT AS n FROM read_csv('settings.csv') WHERE setting = 'workers';

-- 1. Everything a task depends on, directly or through other tasks.
CREATE TABLE reach AS
WITH RECURSIVE walk(plan, task, needs) AS (
  SELECT plan, task, needs FROM needs
  UNION -- not UNION ALL: a pair that was already found is dropped, so a cycle cannot loop for ever
  SELECT w.plan, w.task, n.needs FROM walk w JOIN needs n ON n.plan = w.plan AND n.task = w.needs
)
SELECT * FROM walk;

-- 2. A plan can run if every needed task exists and no task depends on itself.
CREATE TABLE verdicts AS
SELECT p.plan,
       (SELECT string_agg(DISTINCT n.needs, ' ' ORDER BY n.needs) FROM needs n
        WHERE n.plan = p.plan AND NOT EXISTS (FROM tasks t WHERE t.plan = n.plan AND t.task = n.needs)) AS missing,
       (SELECT string_agg(r.task, ' ' ORDER BY r.task) FROM reach r WHERE r.plan = p.plan AND r.task = r.needs) AS in_a_cycle
FROM (SELECT DISTINCT plan FROM tasks) p;
CREATE TABLE runnable AS SELECT plan FROM verdicts WHERE missing IS NULL AND in_a_cycle IS NULL;

-- 3. The longest chain that still follows each task, its own minutes included. The largest value is the critical path.
CREATE TABLE tails AS
WITH RECURSIVE chain(plan, task, minutes, path) AS (
  SELECT t.plan, t.task, t.minutes::INT, t.task FROM tasks t JOIN runnable USING (plan)
  WHERE NOT EXISTS (FROM needs n WHERE n.plan = t.plan AND n.needs = t.task)
  UNION ALL
  SELECT c.plan, t.task, (c.minutes + t.minutes)::INT, t.task || ' > ' || c.path
  FROM chain c JOIN needs n ON n.plan = c.plan AND n.task = c.task JOIN tasks t ON t.plan = n.plan AND t.task = n.needs
)
SELECT plan, task, max(minutes) AS tail, max({'minutes': minutes, 'path': path}).path AS path FROM chain GROUP BY ALL;

-- 4. A schedule for a few workers. Order: longest tail first, which also puts every task after what it needs.
CREATE TABLE sequence AS
SELECT plan, t.task, t.minutes::INT AS minutes, row_number() OVER (PARTITION BY plan ORDER BY tail DESC, t.task) AS turn
FROM tasks t JOIN tails USING (plan, task);
CREATE TABLE schedule AS
WITH RECURSIVE run(plan, turn, free, done, task, worker, begins, ends) AS (
  SELECT plan, 0, list_transform(range((SELECT n FROM workers)), lambda x: 0::INT), MAP {'': 0}, '', 0, 0, 0 FROM runnable
  UNION ALL
  SELECT plan, turn, list_transform(free, lambda f, i: if(i = w, b + minutes, f)), map_concat(done, MAP {task: b + minutes}), task, w, b, b + minutes
  FROM (SELECT r.plan, s.turn, r.free, r.done, s.task, s.minutes, list_position(r.free, list_min(r.free))::INT AS w,
               greatest(list_min(r.free), coalesce((SELECT max(r.done[n.needs]) FROM needs n WHERE n.plan = s.plan AND n.task = s.task), 0))::INT AS b
        FROM run r JOIN sequence s ON s.plan = r.plan AND s.turn = r.turn + 1)
)
SELECT plan, task, worker, begins, ends FROM run WHERE turn > 0;
