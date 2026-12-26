-- Checks what the client saw against the database, and the load test against queueing arithmetic.
CREATE TABLE sent AS SELECT * FROM read_csv('out/submitted.csv');
CREATE TABLE listed AS SELECT * FROM read_csv('out/listed.csv');
CREATE TABLE kept AS SELECT * FROM read_csv('out/kept.csv');
CREATE TABLE leases AS SELECT * FROM read_csv('out/leases.csv');
CREATE TABLE settings AS SELECT queue.*, load.seconds FROM read_json('settings.json');
CREATE TABLE load AS SELECT * FROM read_csv('out/load.csv');
CREATE TABLE samples AS SELECT * FROM read_csv('out/samples.csv');

COPY (SELECT s.attempt, s.key, s.status, s.id FROM sent s WHERE s.status <> 202 ORDER BY attempt) TO 'out/repeated_requests.csv' (HEADER);
COPY (SELECT k.id, k.document FROM kept k WHERE k.document LIKE 'doc-%' AND k.id NOT IN (SELECT id FROM listed) ORDER BY id) TO 'out/lost_from_the_list.csv' (HEADER);
COPY (FROM leases ORDER BY step) TO 'out/lease_story.csv' (HEADER);

-- Predict first. Capacity is workers divided by work time; a queue fills only above it.
CREATE TABLE predicted AS
SELECT r.rate, 1000.0 * workers / work_ms AS capacity, rate / capacity AS utilisation,
       CASE WHEN rate > capacity AND waiting_places / (rate - capacity) < seconds THEN waiting_places / (rate - capacity) END AS full_after_s
FROM settings CROSS JOIN (SELECT DISTINCT requests_per_second AS rate FROM load) r;
COPY (SELECT rate AS requests_per_second, capacity::INT AS capacity_per_second, round(100 * utilisation)::INT AS utilisation_pct,
             coalesce(round(full_after_s, 1)::VARCHAR, 'never') AS queue_full_after_seconds FROM predicted ORDER BY rate) TO 'out/prediction.csv' (HEADER);

-- Then compare with what happened on this computer. These numbers differ a little on every run.
CREATE TABLE observed AS
SELECT l.requests_per_second AS rate, count(*) FILTER (status = 429) AS refused,
       min(planned_ms) FILTER (status = 429) / 1000.0 AS first_refusal_s,
       avg(took_ms) FILTER (status = 200) AS time_in_system_ms, max(took_ms) AS longest_ms,
       count(*) FILTER (status = 200 AND planned_ms + took_ms <= s.seconds * 1000) / any_value(s.seconds) AS finished_per_second,
       (SELECT avg(in_system) FROM samples x WHERE x.requests_per_second = l.requests_per_second) AS average_in_system
FROM load l CROSS JOIN settings s GROUP BY l.requests_per_second;
COPY (SELECT rate, refused, round(first_refusal_s, 2) AS first_refusal_s, round(time_in_system_ms) AS time_in_system_ms, round(longest_ms) AS longest_ms,
             round(finished_per_second, 1) AS finished_per_second, round(average_in_system, 1) AS average_in_system,
             round((SELECT count(*) FROM load x WHERE x.requests_per_second = rate AND status = 200) / seconds * time_in_system_ms / 1000, 1) AS littles_law_says
      FROM observed CROSS JOIN settings ORDER BY rate) TO 'out/measured-here.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'a repeated request returns the first job and creates no second one',
        (SELECT count(*) = 24 AND count(DISTINCT id) = 24 FROM sent WHERE status = 202) AND (SELECT count(DISTINCT id) = 1 FROM sent WHERE key = 'k04')),
    (2, 'a key reused for another document is refused',
        (SELECT bool_or(status = 409) FROM sent WHERE key = 'k09')),
    (3, 'the list shows every job that still exists',
        (SELECT count(*) = 0 FROM read_csv('out/lost_from_the_list.csv', all_varchar = true))),
    (4, 'the list shows no job twice',
        (SELECT count(*) = count(DISTINCT id) FROM listed)),
    (5, 'a worker whose lease ended cannot finish the job',
        (SELECT bool_and(CASE step WHEN 4 THEN status = 409 WHEN 5 THEN status = 200 ELSE true END) FROM leases) AND (SELECT count(*) = 1 FROM kept WHERE finished_by = 'worker B')),
    (6, 'requests are refused only above the predicted capacity',
        (SELECT bool_and((refused > 0) = (full_after_s IS NOT NULL)) AND count(full_after_s) > 0 FROM observed JOIN predicted USING (rate))),
    (7, 'the first refusal comes close to the predicted moment',
        (SELECT coalesce(bool_and(abs(first_refusal_s - full_after_s) <= 0.4 * full_after_s), false) FROM observed JOIN predicted USING (rate) WHERE full_after_s IS NOT NULL)),
    (8, 'nobody waits longer than one second',
        (SELECT max(longest_ms) < 1000 FROM observed))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
