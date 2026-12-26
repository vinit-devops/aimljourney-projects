-- Builds two dataset versions from raw files. Rows that break the contract are kept aside, not dropped silently.
CREATE TABLE raw AS
SELECT parse_filename(filename) AS file, row_number() OVER (PARTITION BY filename) AS line, * EXCLUDE (filename)
FROM read_csv('fixtures/raw/*.csv', all_varchar = true, filename = true, header = true);

-- The contract. The table enforces types and rules; the CASE names the first rule a row breaks.
CREATE TABLE examples (
  id VARCHAR NOT NULL CHECK (regexp_full_match(id, 'E[0-9]{3}')),
  text VARCHAR NOT NULL CHECK (length(text) BETWEEN 5 AND 200),
  label VARCHAR NOT NULL CHECK (label IN ('billing', 'access', 'bug')),
  source VARCHAR NOT NULL CHECK (source IN ('own', 'licensed', 'synthetic')),
  created DATE NOT NULL,
  file VARCHAR NOT NULL,
  PRIMARY KEY (id)
);
CREATE TABLE judged AS
SELECT *, CASE
    WHEN NOT regexp_full_match(coalesce(id, ''), 'E[0-9]{3}') THEN 'bad id'
    WHEN length(coalesce(text, '')) NOT BETWEEN 5 AND 200 THEN 'text missing or too long'
    WHEN label NOT IN ('billing', 'access', 'bug') THEN 'unknown label'
    WHEN source NOT IN ('own', 'licensed', 'synthetic') THEN 'source not allowed'
    WHEN try_cast(created AS DATE) IS NULL THEN 'created is not a date'
    WHEN row_number() OVER (PARTITION BY id ORDER BY file, line) > 1 THEN 'duplicate id'
  END AS problem
FROM raw;
INSERT INTO examples SELECT id, text, label, source, created::DATE, file FROM judged WHERE problem IS NULL;
COPY (SELECT file, line, id, problem FROM judged WHERE problem IS NOT NULL AND problem <> 'duplicate id' ORDER BY file, line) TO 'out/rejected.csv' (HEADER);

-- Same rows, same order, same bytes: sorting by id is what makes the hash repeatable.
COPY (SELECT e.id, e.text, e.label, e.source, e.created FROM examples e JOIN read_csv('fixtures/recipes.csv') r ON r.file = e.file
      WHERE r.version = 'v1' ORDER BY e.id) TO 'out/dataset-v1.csv' (HEADER);
COPY (SELECT e.id, e.text, e.label, e.source, e.created FROM examples e JOIN read_csv('fixtures/recipes.csv') r ON r.file = e.file
      WHERE r.version = 'v2' ORDER BY e.id) TO 'out/dataset-v2.csv' (HEADER);
