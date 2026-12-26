-- Gives every passage and question a vector you can read: one number for each concept in fixtures/concepts.csv.
CREATE TABLE texts AS
SELECT id, text FROM read_csv('fixtures/passages.csv') UNION ALL SELECT id, text FROM read_csv('fixtures/questions.csv');
CREATE TABLE concepts AS SELECT concept, word, dense_rank() OVER (ORDER BY concept) AS place FROM read_csv('fixtures/concepts.csv');
CREATE TABLE words AS SELECT id, unnest(regexp_extract_all(lower(text), '[a-z]+')) AS word FROM texts;

-- The last number is a small constant, because a vector of zeros has no direction.
CREATE TABLE vectors AS
SELECT id, list(value ORDER BY place) || [0.1] AS vector FROM (
  SELECT t.id, p.place, count(w.word)::DOUBLE AS value
  FROM texts t CROSS JOIN (SELECT DISTINCT place FROM concepts) p
  LEFT JOIN (SELECT words.id, words.word, concepts.place FROM words JOIN concepts USING (word)) w ON w.id = t.id AND w.place = p.place
  GROUP BY ALL
) GROUP BY id;

COPY (SELECT string_agg(json_object('index', json_object('_index', 'passages', '_id', id)) || chr(10)
                        || json_object('text', text, 'vector', vector) || chr(10), '' ORDER BY id) AS body
      FROM read_csv('fixtures/passages.csv') JOIN vectors USING (id)) TO 'out/bulk.csv' (HEADER);
COPY (SELECT id, text, to_json(vector) AS vector FROM read_csv('fixtures/questions.csv') JOIN vectors USING (id) ORDER BY id)
  TO 'out/questions.csv' (HEADER);
