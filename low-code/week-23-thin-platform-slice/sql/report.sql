-- The release check: contract tests, audit trail, access and compatibility, read from evidence files.
CREATE TABLE results AS FROM read_json('out/results.jsonl');
CREATE TABLE audit AS SELECT row_number() OVER () AS n, * FROM read_json('out/audit.jsonl');
CREATE TABLE trails AS SELECT request_id, string_agg(step, ' ' ORDER BY n) AS steps, arg_max(chain, n) AS chain FROM audit GROUP BY request_id;
CREATE TABLE users AS SELECT key AS name, value->>'tenant' AS tenant, value->>'role' AS role
FROM (SELECT unnest(map_entries(content::JSON::MAP(VARCHAR, JSON)), recursive := true) FROM read_text('policy/users/data.json'));
CREATE TABLE documents AS SELECT unnest(documents, recursive := true) FROM read_json('documents.json');
CREATE TABLE leaks AS
SELECT r.case_id, r.name, d.id FROM (SELECT case_id, "user" AS name, unnest(string_split(citations, ' ')) AS id FROM results WHERE citations <> '') r
JOIN documents d USING (id) JOIN users u ON u.name = r.name
WHERE d.tenant <> u.tenant OR (d.level = 'confidential' AND u.role <> 'hr');

-- Compare the released contract with the new one, field by field. Taking away or demanding more breaks callers.
CREATE TABLE fields AS
WITH files AS (SELECT CASE WHEN filename LIKE '%released%' THEN 'old' ELSE 'new' END AS version, content::JSON->'components'->'schemas' AS s FROM read_text('contract/*.json')),
kinds AS (SELECT version, k AS kind, s->k AS body FROM files, (SELECT unnest(['Question', 'Answer', 'Problem']) AS k))
SELECT version, kind, unnest(json_keys(body->'properties')) AS field, body FROM kinds;
CREATE TABLE flat AS SELECT version, kind, field, body->'properties'->field->>'type' AS type, coalesce(list_contains((body->'required')::VARCHAR[], field), false) AS required FROM fields;
CREATE TABLE contract_changes AS
SELECT coalesce(o.kind, n.kind) AS part, coalesce(o.field, n.field) AS field,
       CASE WHEN n.field IS NULL THEN 'removed' WHEN o.field IS NULL AND n.required THEN 'added, required' WHEN o.field IS NULL THEN 'added, optional'
            WHEN o.type <> n.type THEN 'type changed' WHEN n.required AND NOT o.required THEN 'now required' ELSE 'now optional' END AS change,
       change IN ('removed', 'type changed') OR (part = 'Question' AND change IN ('added, required', 'now required')) OR (part <> 'Question' AND change = 'now optional') AS breaking
FROM (FROM flat WHERE version = 'old') o FULL JOIN (FROM flat WHERE version = 'new') n ON o.kind = n.kind AND o.field = n.field
WHERE o.field IS NULL OR n.field IS NULL OR o.type <> n.type OR o.required <> n.required;
COPY (FROM contract_changes ORDER BY part, field) TO 'out/contract_changes.csv' (HEADER);

CREATE TABLE release AS
SELECT concat_ws('; ',
  CASE WHEN (SELECT bool_or(contract_problems <> '' OR status <> expected_status) FROM results) THEN 'contract tests failed' END,
  CASE WHEN (SELECT count(*) FROM contract_changes WHERE breaking) > 0 THEN 'the contract breaks callers' END,
  CASE WHEN (SELECT count(*) FROM leaks) > 0 THEN 'a document reached the wrong person' END,
  CASE WHEN (SELECT count(*) FROM results LEFT JOIN trails USING (request_id) WHERE status IN (200, 403) AND coalesce(steps, '') NOT LIKE 'request policy%response') > 0 THEN 'the audit trail has gaps' END
) AS reasons;
ALTER TABLE release ADD COLUMN decision VARCHAR;
UPDATE release SET decision = CASE WHEN reasons = '' THEN 'release' ELSE 'stop' END;
COPY (SELECT decision, reasons FROM release) TO 'out/release.csv' (HEADER);
COPY (SELECT case_id, adapter, "user", status, citations, answer FROM results ORDER BY case_id, adapter) TO 'out/answers.csv' (HEADER);
COPY (SELECT request_id, chain, steps FROM trails ORDER BY request_id) TO 'out/trails.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every reply matches the contract and the expected status',
        (SELECT count(*) = 20 AND bool_and(contract_problems = '' AND status = expected_status) FROM results)),
    (2, 'swapping the model by a setting changes no status and no citation',
        (SELECT count(*) = 10 AND bool_and(a.status = b.status AND a.citations = b.citations) FROM results a JOIN results b USING (case_id) WHERE a.adapter = 'alpha' AND b.adapter = 'beta')),
    (3, 'a denied request stops before retrieval and is still in the audit trail',
        (SELECT count(*) = 4 AND bool_and(steps = 'request policy response') FROM trails JOIN results USING (request_id) WHERE status = 403)),
    (4, 'every answer from a model has a complete audit trail',
        (SELECT count(*) >= 10 AND bool_and(steps = 'request policy retrieval model response') FROM trails JOIN results USING (request_id) WHERE status = 200 AND citations <> '')),
    (5, 'nobody receives a document they may not read',
        (SELECT count(*) = 0 FROM leaks)),
    (6, 'the new contract breaks no existing caller',
        (SELECT count(*) = 0 FROM contract_changes WHERE breaking)),
    (7, 'the release check says yes',
        (SELECT decision = 'release' FROM release))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
