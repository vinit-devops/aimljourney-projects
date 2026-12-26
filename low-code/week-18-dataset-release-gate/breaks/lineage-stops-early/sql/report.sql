-- Provenance, recall and the release gate.
CREATE TABLE first AS FROM read_csv('out/first-build.csv');
CREATE TABLE second AS FROM read_csv('out/second-build.csv');
CREATE TABLE raw_rows AS SELECT count(*) AS rows FROM read_csv('fixtures/raw/*.csv', all_varchar = true);
CREATE TABLE settings AS FROM read_json('fixtures/settings.json');
COPY (SELECT artifact, sha256 FROM second ORDER BY artifact) TO 'out/hashes.csv' (HEADER);

-- One graph: raw file -> dataset version -> model -> product. Walk it from the recalled file.
CREATE TABLE edges AS
SELECT file AS parent, version AS child, 'dataset' AS kind FROM read_csv('fixtures/recipes.csv')
UNION ALL SELECT parent, child, CASE kind WHEN 'shipped in' THEN 'product' WHEN 'used by' THEN 'product' ELSE 'model' END FROM read_csv('fixtures/lineage.csv');
COPY (
  WITH RECURSIVE reached AS (
    SELECT child AS name, kind, 1 AS steps, parent || ' > ' || child AS path FROM edges WHERE parent = (SELECT recalled_file FROM settings)
    UNION SELECT e.child, e.kind, r.steps + 1, r.path || ' > ' || e.child FROM reached r JOIN edges e ON e.parent = r.name AND r.steps < 2
  ) SELECT * FROM reached ORDER BY steps, name
) TO 'out/recall.csv' (HEADER);

-- The gate reads evidence, never opinions. Each rule gives its own reason.
CREATE TABLE ancestry AS
WITH RECURSIVE up AS (
  SELECT child AS model, parent FROM edges WHERE kind = 'model'
  UNION SELECT u.model, e.parent FROM up u JOIN edges e ON e.child = u.parent
) SELECT DISTINCT model, parent AS dataset FROM up WHERE parent IN ('v1', 'v2');
CREATE TABLE shares AS
SELECT 'v1' AS dataset, avg((source = 'synthetic')::INT) AS synthetic FROM read_csv('out/dataset-v1.csv')
UNION ALL SELECT 'v2', avg((source = 'synthetic')::INT) FROM read_csv('out/dataset-v2.csv');
CREATE TABLE gate AS
SELECT *, CASE WHEN reasons = '' THEN 'release' ELSE 'block' END AS decision FROM (SELECT a.model, a.dataset, round(100 * s.synthetic, 1) AS synthetic_pct,
       concat_ws('; ',
         CASE WHEN NOT (v.signature_valid AND v.hash_matches) THEN 'dataset does not match its signed manifest' END,
         CASE WHEN s.synthetic > (SELECT max_synthetic_share FROM settings) THEN 'too much synthetic data' END,
         CASE WHEN p.model IS NULL THEN 'no package list' WHEN p.flawed <> '' THEN 'known flaw in ' || p.flawed END) AS reasons
FROM ancestry a JOIN shares s USING (dataset) JOIN second v ON v.artifact = 'dataset-' || a.dataset || '.csv'
LEFT JOIN (SELECT model, coalesce(string_agg(package || ' ' || version, ', ') FILTER (known_flaw), '') AS flawed
           FROM read_csv('fixtures/packages.csv') GROUP BY model) p USING (model)
WHERE a.model LIKE 'sorter%');
COPY (SELECT model, dataset, synthetic_pct, decision, reasons FROM gate ORDER BY model) TO 'out/gate.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every raw row is either accepted or rejected with a reason',
        (SELECT (SELECT count(*) FROM read_csv('out/dataset-v2.csv')) + (SELECT count(*) FROM read_csv('out/rejected.csv') WHERE problem <> '') = (SELECT sum(rows) FROM raw_rows))),
    (2, 'building twice gives byte-identical datasets',
        (SELECT count(*) = 2 FROM first f JOIN second s USING (artifact, sha256))),
    (3, 'the signed manifest matches both datasets before release',
        (SELECT count(*) = 2 AND bool_and(signature_valid AND hash_matches) FROM second)),
    (4, 'a label changed after signing is detected',
        (SELECT count(*) = 1 FROM read_csv('out/after-tampering.csv') WHERE signature_valid AND NOT hash_matches AND artifact = 'dataset-v2.csv')),
    (5, 'the recalled file is traced to every model and product it reached',
        (SELECT string_agg(name, ' ' ORDER BY name) = 'mobile-app-7 sorter-2 sorter-2-small' FROM read_csv('out/recall.csv') WHERE kind <> 'dataset')),
    (6, 'models that never saw the recalled file stay out of the recall',
        (SELECT count(*) = 0 FROM read_csv('out/recall.csv') WHERE name IN ('sorter-1', 'embed-1', 'help-desk-3', 'search-5'))),
    (7, 'the gate blocks only the release with a flawed library',
        (SELECT string_agg(model, ' ' ORDER BY model) FILTER (decision = 'block') = 'sorter-2-small' FROM gate))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
