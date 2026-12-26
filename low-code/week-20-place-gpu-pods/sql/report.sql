-- Which pods run, which wait and why, and how many GPUs sit idle.
CREATE TABLE rows AS FROM read_csv('out/placement.csv', types = {'pending_because': 'VARCHAR', 'node': 'VARCHAR', 'model_fits_card': 'BOOLEAN'});
CREATE TABLE pods AS FROM rows WHERE pod NOT LIKE 'free on%';
COPY (SELECT pod, any_value(gpus) AS gpus, max(coalesce(node, 'pending')) FILTER (setup = 'spread') AS spread,
             max(coalesce(node, 'pending')) FILTER (setup = 'pack') AS pack, max(coalesce(node, 'pending')) FILTER (setup = 'pack-by-attributes') AS pack_by_attributes
      FROM pods GROUP BY pod ORDER BY min(rowid)) TO 'out/pods.csv' (HEADER);
COPY (SELECT setup, pod, pending_because FROM pods WHERE node IS NULL ORDER BY setup DESC, pod) TO 'out/pending.csv' (HEADER);
COPY (SELECT setup, count(*) FILTER (pod NOT LIKE 'free on%' AND node IS NOT NULL) AS running, count(*) FILTER (node IS NULL) AS pending,
             count(*) FILTER (NOT model_fits_card) AS on_a_card_too_small, sum(gpus) FILTER (pod LIKE 'free on%')::INT AS idle_gpus
      FROM rows GROUP BY setup ORDER BY min(rows.rowid)) TO 'out/setups.csv' (HEADER);
COPY (FROM read_csv('out/lint.csv') ORDER BY deployment, problem) TO 'out/manifest_problems.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'no node is given more GPUs than it has',
        (SELECT bool_and(used <= n.gpus) FROM (SELECT setup, node, sum(gpus) AS used FROM pods WHERE node IS NOT NULL GROUP BY ALL) u JOIN read_csv('nodes.csv') n ON n.name = u.node)),
    (2, 'spreading small pods leaves the four-GPU pod pending',
        (SELECT node IS NULL FROM pods WHERE setup = 'spread' AND pod = 'chat-large-1')),
    (3, 'packing small pods leaves room for the four-GPU pod',
        (SELECT node IS NOT NULL FROM pods WHERE setup = 'pack' AND pod = 'chat-large-1')),
    (4, 'counting GPUs can put a model on a card that is too small',
        (SELECT count(*) > 0 FROM pods WHERE setup = 'spread' AND NOT model_fits_card)),
    (5, 'matching card attributes never does',
        (SELECT count(*) = 0 FROM pods WHERE setup = 'pack-by-attributes' AND NOT model_fits_card)),
    (6, 'a pod without the toleration stays pending and says why',
        (SELECT count(*) = 3 FROM pods WHERE pod = 'forgot-toleration-1' AND node IS NULL AND pending_because LIKE '%untolerated taint%')),
    (7, 'the manifest rules flag the careless and the forgetful Deployment only',
        (SELECT string_agg(DISTINCT deployment, ' ' ORDER BY deployment) = 'careless forgot-toleration' FROM read_csv('out/lint.csv')))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
