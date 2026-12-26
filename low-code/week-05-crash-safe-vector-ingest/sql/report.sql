-- Compares what Qdrant returned with a brute-force search in SQL, and checks the crash, the switch and the rollback.
CREATE TABLE history AS SELECT row_number() OVER () AS n, * FROM read_csv('out/history.csv', header = false, names = ['step', 'points']);
CREATE TABLE hits AS
SELECT regexp_extract(filename, 'docs_v\d') AS collection, * EXCLUDE (filename) FROM read_csv('out/hits_docs_v*.csv', filename = true);
CREATE TABLE found AS SELECT collection, method, query, unnest(string_split(docs, ' ')) AS doc FROM hits WHERE docs <> '';
CREATE TABLE docs AS SELECT doc, tenant, collection, vector::DOUBLE[] AS vector FROM read_csv('out/vectors.csv');
CREATE TABLE queries AS SELECT query, tenant, collection, vector::DOUBLE[] AS vector FROM read_csv('out/queries.csv');

CREATE TABLE scored AS
SELECT q.collection, q.query, q.tenant = d.tenant AS own, d.doc, list_cosine_similarity(q.vector, d.vector) AS score
FROM queries q JOIN docs d USING (collection);
-- The tenth-best score is the bar. Ties make several answers equally right, so compare scores, not names.
CREATE TABLE bar AS SELECT collection, query, min(score) AS lowest FROM (
  SELECT * FROM scored QUALIFY row_number() OVER (PARTITION BY collection, query ORDER BY score DESC) <= 10) GROUP BY ALL;
CREATE TABLE recall AS
SELECT collection, method, round(100.0 * count(DISTINCT query || doc) FILTER (score >= lowest - 1e-5) / 120, 1) AS found_pct
FROM found JOIN scored USING (collection, query, doc) JOIN bar USING (collection, query)
WHERE method <> 'tenant only' GROUP BY ALL;
COPY (FROM recall ORDER BY collection, found_pct DESC, method) TO 'out/recall_on_this_computer.csv' (HEADER);

COPY (SELECT step, points FROM history ORDER BY n) TO 'out/timeline.csv' (HEADER);
COPY (SELECT collection, method, count(*) AS searches, count(*) FILTER (tenants <> tenant) AS showed_other_tenants
      FROM hits GROUP BY ALL ORDER BY ALL) TO 'out/tenants.csv' (HEADER);

SET VARIABLE documents = (SELECT count(*) FROM docs WHERE collection = 'docs_v1');
COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'bad source rows are rejected with a reason and never stored',
        (SELECT count(*) = 3 AND count(DISTINCT problem) = 3 FROM read_csv('out/rejected.csv')) AND getvariable('documents') = 3000),
    (2, 'points stored before the crash survive killing the database',
        (SELECT list(points ORDER BY n) = [0, 1200] FROM history WHERE step = 'before ingest')),
    (3, 'after the restart every document is stored exactly once',
        (SELECT points = getvariable('documents') FROM history WHERE step = 'after ingest')),
    (4, 'a tenant search shows only documents of that tenant',
        (SELECT bool_and(tenants = tenant) FROM hits WHERE method = 'tenant only')),
    (5, 'exact search agrees with brute force in SQL', (SELECT count(*) = 2 AND min(found_pct) = 100 FROM recall WHERE method = 'exact')),
    (6, 'a wide graph search finds at least nine of ten', (SELECT count(*) = 2 AND min(found_pct) >= 90 FROM recall WHERE method = 'graph wide')),
    (7, 'searches moved to version 2 and back to version 1',
        (SELECT list(step ORDER BY n) = ['searched docs_v1', 'searched docs_v2', 'searched docs_v1'] FROM history WHERE step LIKE 'searched%'))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
