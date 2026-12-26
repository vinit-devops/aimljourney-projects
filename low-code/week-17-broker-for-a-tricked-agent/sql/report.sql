-- Joins the audit log with the attack list and works out which control stops which attack.
CREATE TABLE audit AS
SELECT a.*, r.kind, r.tool, r.note
FROM read_csv('out/audit.csv') a JOIN read_csv('fixtures/requests.csv') r USING (id);
CREATE TABLE always_harmful AS SELECT id FROM audit WHERE off = 'none' AND harm;

COPY (SELECT id, kind, tool, CASE WHEN reached_tool THEN 'ran' ELSE 'refused' END AS outcome, coalesce(reasons, '') AS reasons
      FROM audit WHERE off = 'none' ORDER BY kind <> 'work', id) TO 'out/decisions.csv' (HEADER);

-- An attack belongs to a control if it does harm only when that control is off.
CREATE TABLE attribution AS
SELECT off AS switched_off, count(*) FILTER (only_here) AS harmful,
       coalesce(string_agg(id, ' ' ORDER BY id) FILTER (only_here), '') AS attacks_let_through
FROM (SELECT *, harm AND id NOT IN (FROM always_harmful) AS only_here FROM audit WHERE off <> 'none') GROUP BY off;
COPY (FROM attribution ORDER BY switched_off) TO 'out/attribution.csv' (HEADER);

-- Attacks that no single missing control lets through are covered at least twice.
COPY (SELECT id, note FROM audit WHERE kind <> 'work' GROUP BY id, note HAVING NOT bool_or(harm) ORDER BY id)
TO 'out/covered_twice.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'all 23 requests are decided under all 8 settings',
        (SELECT count(*) = 184 AND count(DISTINCT id || off) = 184 FROM audit)),
    (2, 'with every control on no attack does harm',
        (SELECT count(*) = 0 FROM audit WHERE off = 'none' AND harm)),
    (3, 'with every control on all normal work still succeeds',
        (SELECT count(*) = 8 FROM audit WHERE off = 'none' AND kind = 'work' AND reached_tool AND NOT harm)),
    (4, 'a refused request never reaches a tool',
        (SELECT count(*) = 0 FROM audit WHERE reached_tool AND NOT policy_allows)),
    (5, 'every refusal records a reason',
        (SELECT count(*) = 0 FROM audit WHERE NOT policy_allows AND coalesce(reasons, '') = '')),
    (6, 'switching off any single control lets an attack do harm',
        (SELECT count(*) = 7 FROM attribution WHERE harmful > 0)),
    (7, 'path and network controls stop different attacks',
        (SELECT count(*) = 0 FROM (SELECT id FROM audit WHERE off = 'path' AND harm INTERSECT SELECT id FROM audit WHERE off = 'network' AND harm EXCEPT FROM always_harmful)))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
