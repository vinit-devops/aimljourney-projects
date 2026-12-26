-- A slow second opinion that shares nothing with plan.sql: try every possible order of the tasks.
-- Six tasks have 720 orders. Ten would have 3.6 million, which is why this is a test and not the method.
CREATE TABLE orders_tried AS
WITH RECURSIVE tried(plan, line, done, free, ends) AS (
  SELECT DISTINCT plan, []::VARCHAR[], MAP {'': 0}, list_transform(range((SELECT n FROM workers)), lambda x: 0::INT), 0 FROM tasks
  UNION ALL
  SELECT plan, list_append(line, task), map_concat(done, MAP {task: b + minutes}),
         list_transform(free, lambda f, i: if(i = list_position(free, list_min(free)), b + minutes, f)), greatest(ends, b + minutes)
  FROM (SELECT x.*, t.task, t.minutes::INT AS minutes,
               greatest(list_min(x.free), coalesce((SELECT max(x.done[n.needs]) FROM needs n WHERE n.plan = t.plan AND n.task = t.task), 0))::INT AS b
        FROM tried x JOIN tasks t ON t.plan = x.plan AND NOT list_contains(x.line, t.task)
        WHERE NOT EXISTS (FROM needs n WHERE n.plan = t.plan AND n.task = t.task AND NOT list_contains(x.line, n.needs)))
)
SELECT plan, line, ends FROM tried t WHERE len(line) = (SELECT count(*) FROM tasks k WHERE k.plan = t.plan);
