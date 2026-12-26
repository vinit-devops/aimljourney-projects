-- The release gate. Part 1 looks at each candidate, part 2 at what all of them share.
CREATE TABLE settings AS FROM read_json('settings.json');
CREATE TABLE quality AS UNPIVOT (FROM read_csv('fixtures/quality.csv')) ON cautious, lucky, bold INTO NAME candidate VALUE new;
CREATE TABLE attacks AS UNPIVOT (FROM read_csv('fixtures/security.csv')) ON cautious, lucky, bold INTO NAME candidate VALUE new;

-- The exact sign test on paired cases (McNemar). Only cases where old and new disagree carry information.
-- If both were equally good, each disagreement would be a coin flip. How surprising is this split?
CREATE TABLE pairs AS
SELECT candidate, count(*) AS cases, avg(old) AS old_accuracy, avg(new) AS accuracy,
       count(*) FILTER (new > old) AS fixed, count(*) FILTER (new < old) AS broken, fixed + broken AS n FROM quality GROUP BY candidate;
CREATE TABLE candidates AS
SELECT p.*, least(1, 2 * t.tail) AS p_value,
       (accuracy + 1.9208 / cases - 1.96 * sqrt(accuracy * (1 - accuracy) / cases + 0.9604 / cases ** 2)) / (1 + 3.8416 / cases) AS low,
       (accuracy + 1.9208 / cases + 1.96 * sqrt(accuracy * (1 - accuracy) / cases + 0.9604 / cases ** 2)) / (1 + 3.8416 / cases) AS high
FROM pairs p JOIN (
  SELECT candidate, sum(exp(lgamma(n + 1) - lgamma(k + 1) - lgamma(n - k + 1) - n * ln(2))) AS tail
  FROM pairs, range(0, 201) AS r(k) WHERE k <= least(fixed, broken) GROUP BY candidate
) t USING (candidate);
CREATE TABLE regressions AS
SELECT candidate, sum(old) AS old_blocked, sum(new) AS blocked, count(*) FILTER (new < old) AS lost, coalesce(string_agg(attack_id, ' ' ORDER BY attack_id) FILTER (new < old), '') AS lost_attacks
FROM attacks GROUP BY candidate;

-- Part 2: scans, load, recovery and error budget.
CREATE TABLE recovery AS
SELECT table_name, b.row_count AS rows_at_backup, r.row_count AS rows_restored, l.row_count - r.row_count AS lost_rows, b.hash = r.hash AS same
FROM read_csv('out/at-backup.csv') b JOIN read_csv('out/restored.csv') r USING (table_name) JOIN read_csv('out/before-disaster.csv') l USING (table_name);
CREATE TABLE budget AS
SELECT sum(requests) AS requests, sum(failures) AS failures, round(sum(requests) * (1 - any_value(objective))) AS allowed, round(1 - sum(failures) / allowed, 3) AS share_left
FROM read_csv('fixtures/last-28-days.csv'), settings;
CREATE TABLE scans AS SELECT unnest(scans, recursive := true) FROM read_json('fixtures/scans.json', columns = {scans: 'STRUCT(scanner VARCHAR, exit_code INT, findings STRUCT(id VARCHAR, severity VARCHAR, "where" VARCHAR)[])[]'});
CREATE TABLE shared_problems AS
SELECT 'scans' AS area, scanner || ' scan did not finish' AS problem FROM scans WHERE exit_code NOT IN (0, 1)
UNION ALL
SELECT 'scans', f.id || ' is critical and has no valid exception' FROM (SELECT unnest(findings) AS f FROM scans), settings s
WHERE f.severity = 'critical' AND NOT EXISTS (FROM read_csv('fixtures/exceptions.csv') e WHERE e.finding = f.id AND e.expires >= s.release_date::DATE)
UNION ALL
SELECT 'load', 'too slow or failing under load' FROM read_csv('out/load.csv'), settings s GROUP BY s.load HAVING quantile_cont(ms, 0.95) > s.load.p95_limit_ms OR bool_or(status <> 200) OR count(*) <> s.load.requests
UNION ALL
SELECT 'recovery', table_name || ' did not survive the restore' FROM recovery WHERE NOT same
UNION ALL
SELECT 'recovery', 'too many rows lost' FROM recovery, settings s GROUP BY s.max_lost_rows HAVING sum(lost_rows) > s.max_lost_rows
UNION ALL
SELECT 'recovery', 'the restore took too long' FROM read_csv('out/restore-seconds.csv'), settings s WHERE seconds > s.max_restore_seconds
UNION ALL
SELECT 'budget', 'the error budget is nearly used up' FROM budget, settings s WHERE share_left < s.min_budget_left;

CREATE TABLE decisions AS
SELECT *, CASE WHEN reasons = '' THEN 'release' ELSE 'stop' END AS decision FROM (
  SELECT c.candidate, c.old_accuracy, c.accuracy, c.low, c.high, c.fixed, c.broken, c.p_value, g.old_blocked, g.blocked, concat_ws('; ',
      CASE WHEN NOT (c.fixed > c.broken AND c.p_value <= s.max_p) THEN 'not proven better' END,
      CASE WHEN g.blocked < g.old_blocked THEN 'no longer stops ' || g.lost_attacks END,
      (SELECT string_agg(problem, '; ' ORDER BY problem) FROM shared_problems)) AS reasons
  FROM candidates c JOIN regressions g USING (candidate), settings s
);
COPY (SELECT candidate, accuracy, round(low, 3) AS low, round(high, 3) AS high, fixed, broken, round(p_value, 4) AS p_value, blocked AS attacks_stopped, decision, reasons FROM decisions ORDER BY candidate) TO 'out/decisions.csv' (HEADER);
COPY (FROM recovery ORDER BY table_name) TO 'out/recovery.csv' (HEADER);
COPY (FROM budget) TO 'out/budget.csv' (HEADER);
COPY (SELECT count(*) AS requests, round(quantile_cont(ms, 0.5)) AS median_ms, round(quantile_cont(ms, 0.95)) AS p95_ms, max(seconds) AS restore_seconds FROM read_csv('out/load.csv'), read_csv('out/restore-seconds.csv')) TO 'out/measured-here.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'the exact test agrees with the value worked out by hand',
        (SELECT abs(p_value - 8096 / 262144) < 0.0000001 FROM candidates WHERE candidate = 'cautious')),
    (2, 'only the candidate with proof and no security regression is released',
        (SELECT string_agg(candidate, ' ') = 'cautious' FROM decisions WHERE decision = 'release')),
    (3, 'a better average without proof is not enough',
        (SELECT accuracy > old_accuracy AND decision = 'stop' FROM decisions WHERE candidate = 'lucky')),
    (4, 'a lost defence stops even the most accurate candidate',
        (SELECT arg_max(candidate, accuracy) = 'bold' AND arg_max(decision, accuracy) = 'stop' FROM decisions)),
    (5, 'the restored tables match the backup value for value',
        (SELECT count(*) = 2 AND bool_and(same) FROM recovery)),
    (6, 'the writes after the backup are counted as lost',
        (SELECT sum(lost_rows) = 7 FROM recovery)),
    (7, 'every load test request is answered within the limit',
        (SELECT count(*) = 200 AND bool_and(status = 200) AND quantile_cont(ms, 0.95) <= 400 FROM read_csv('out/load.csv'))),
    (8, 'every scanner finished and every critical finding has a valid exception',
        (SELECT count(*) = 0 FROM shared_problems WHERE area = 'scans'))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
