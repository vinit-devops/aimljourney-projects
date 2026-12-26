-- Cleans the source rows and turns them into batches that Qdrant can store.
-- Everything is derived from the data, so preparing twice gives exactly the same ids and vectors.
CREATE TABLE words AS SELECT * FROM read_csv('fixtures/topics.csv');

-- 3,000 made-up documents: each picks seven words, mostly from its own topic.
CREATE TABLE source AS
SELECT 'doc-' || n AS doc, 'tenant-' || (n % 3 + 1) AS tenant, string_agg(word, ' ' ORDER BY pick) AS text
FROM range(1, 3001) AS d(n), range(7) AS p(pick)
JOIN words ON words.topic = CASE WHEN pick < 5 THEN n // 3 % 10 ELSE (n * 7 + pick) % 10 END
          AND words.place = md5_number_lower(n || '/' || pick) % 12
GROUP BY n
UNION ALL FROM read_csv('fixtures/bad_rows.csv', all_varchar = true); -- rows a real export would contain

CREATE TABLE judged AS
SELECT *, CASE WHEN coalesce(trim(text), '') = '' THEN 'empty text'
               WHEN tenant IS NULL OR NOT regexp_matches(tenant, '^tenant-[1-3]$') THEN 'unknown tenant'
               WHEN row_number() OVER (PARTITION BY doc ORDER BY length(text) DESC) > 1 THEN 'repeated document' END AS problem
FROM source;
COPY (SELECT doc, tenant, problem FROM judged WHERE problem IS NOT NULL ORDER BY doc, problem) TO 'out/rejected.csv' (HEADER);
-- The id comes from the document name. The same document always lands on the same point.
CREATE TABLE docs AS SELECT md5(doc)::UUID AS id, doc, tenant, text FROM judged WHERE problem IS NULL;

-- A simple embedding: every word gets a fixed pseudo-random direction, and a text is the sum of its words.
CREATE MACRO direction(word, d) AS (md5_number_lower(word || ':' || d) % 2001)::DOUBLE / 1000 - 1;
CREATE TABLE queries AS SELECT * FROM read_csv('fixtures/queries.csv');
CREATE TABLE texts AS SELECT doc AS name, text FROM docs UNION ALL SELECT query, text FROM queries;
CREATE TABLE vectors AS
WITH w AS (SELECT name, unnest(string_split(text, ' ')) AS word FROM texts),
     parts AS (SELECT name, size, d, sum(direction(word, d)) AS v FROM w, unnest([32, 64]) AS s(size), range(64) AS r(d) WHERE d < size GROUP BY ALL)
SELECT name, 'docs_v' || (size // 32) AS collection, list(round(v, 3) ORDER BY d) AS vector FROM parts GROUP BY name, size;

COPY (
  SELECT collection, batch, count(*) AS points, CAST(json_object('points', json_group_array(json_object(
           'id', id, 'vector', vector, 'payload', CASE collection WHEN 'docs_v1' THEN json_object('doc', doc, 'tenant', tenant)
                                                  ELSE json_object('doc', doc, 'tenant', tenant, 'words', len(string_split(text, ' '))) END))) AS VARCHAR) AS body
  FROM (SELECT *, (row_number() OVER (PARTITION BY collection ORDER BY id) - 1) // 300 + 1 AS batch
        FROM docs JOIN vectors ON vectors.name = docs.doc)
  GROUP BY ALL ORDER BY collection, batch
) TO 'out/batches.csv' (HEADER);
COPY (SELECT query, tenant, collection, to_json(vector) AS vector FROM queries JOIN vectors ON name = query ORDER BY ALL)
  TO 'out/queries.csv' (HEADER);
COPY (SELECT doc, tenant, collection, to_json(vector) AS vector FROM docs JOIN vectors ON name = doc ORDER BY ALL)
  TO 'out/vectors.csv' (HEADER);
