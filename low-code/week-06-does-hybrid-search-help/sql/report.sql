-- Compares the four rankings question by question, then packs each one into a limited context.
CREATE TABLE questions AS SELECT * FROM read_csv('fixtures/questions.csv');
CREATE TABLE passages AS SELECT id AS doc, text, len(string_split(text, ' ')) AS words FROM read_csv('fixtures/passages.csv');
CREATE TABLE rankings AS SELECT * REPLACE (coalesce(found, '') AS found) FROM read_csv('out/rankings.csv');
CREATE TABLE places AS
SELECT r.id, r.method, r.degraded, q.kind, q.text, q.answer, list_position(string_split(r.found, ' '), q.answer) AS place
FROM rankings r JOIN questions q USING (id);
CREATE TABLE scores AS SELECT *, coalesce(1.0 / place, 0) AS reciprocal, coalesce(place = 1, false) AS first FROM places;

COPY (SELECT method, kind, count(*) AS questions, count(*) FILTER (first) AS answer_first,
             count(*) FILTER (place <= 3) AS answer_in_top_3, round(avg(reciprocal), 3) AS mean_reciprocal_rank
      FROM scores GROUP BY GROUPING SETS ((method, kind), (method)) ORDER BY method, kind NULLS LAST) TO 'out/scores.csv' (HEADER);

-- Paired: on the same question, did hybrid put the answer higher or lower than each single method?
COPY (SELECT other.method AS compared_with, count(*) FILTER (h.reciprocal > other.reciprocal) AS hybrid_better,
             count(*) FILTER (h.reciprocal = other.reciprocal) AS same, count(*) FILTER (h.reciprocal < other.reciprocal) AS hybrid_worse,
             coalesce(string_agg(h.id, ' ' ORDER BY h.id) FILTER (h.reciprocal < other.reciprocal), '') AS worse_on
      FROM scores h JOIN scores other USING (id) WHERE h.method = 'hybrid' AND other.method <> 'hybrid'
      GROUP BY other.method ORDER BY ALL) TO 'out/paired.csv' (HEADER);
COPY (SELECT id, kind, any_value(text) AS question, max(place) FILTER (method = 'words') AS words, max(place) FILTER (method = 'vectors') AS vectors,
             max(place) FILTER (method = 'hybrid') AS hybrid, max(place) FILTER (method = 'reranked') AS reranked,
             bool_or(degraded) AS reranker_late
      FROM scores GROUP BY id, kind ORDER BY id) TO 'out/places.csv' (HEADER);

-- Pack passages in order until the next one no longer fits.
SET VARIABLE budget = (SELECT value FROM read_csv('fixtures/settings.csv') WHERE setting = 'context_words');
CREATE TABLE packed AS
SELECT id, method, doc, words, sum(words) OVER (PARTITION BY id, method ORDER BY n) AS used
FROM (SELECT id, method, unnest(string_split(found, ' ')) AS doc, generate_subscripts(string_split(found, ' '), 1) AS n FROM rankings WHERE found <> '')
JOIN passages USING (doc) QUALIFY used <= getvariable('budget');
COPY (SELECT method, count(*) FILTER (doc = answer) AS answers_in_context, round(avg(total), 1) AS average_words
      FROM (SELECT p.*, answer, max(used) OVER (PARTITION BY p.id, method) AS total FROM packed p JOIN questions USING (id))
      GROUP BY method ORDER BY method) TO 'out/context.csv' (HEADER);

CREATE MACRO firsts(m, k) AS (SELECT count(*) FILTER (first) FROM scores WHERE method = m AND kind = k);
COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'all four methods ranked all 36 questions', (SELECT count(*) = 144 AND count(DISTINCT id || method) = 144 FROM rankings)),
    (2, 'word search wins on exact words and vectors win on other words',
        firsts('words', 'exact words') > firsts('vectors', 'exact words') AND firsts('vectors', 'other words') > firsts('words', 'other words')),
    (3, 'hybrid has the best average but is worse on some questions',
        (SELECT max_by(method, r) = 'hybrid' FROM (SELECT method, avg(reciprocal) AS r FROM scores WHERE method <> 'reranked' GROUP BY method))
        AND (SELECT max(hybrid_worse) > 0 FROM read_csv('out/paired.csv') WHERE compared_with <> 'reranked')),
    (4, 'a late reranker is marked and the hybrid order is used',
        (SELECT count(*) = 4 AND bool_and(r.found = h.found) FROM rankings r JOIN rankings h USING (id) WHERE r.degraded AND h.method = 'hybrid')),
    (5, 'the context never exceeds its budget', (SELECT max(used) <= getvariable('budget') FROM packed)),
    (6, 'hybrid brings the answer into the context for every question',
        (SELECT answers_in_context = 36 FROM read_csv('out/context.csv') WHERE method = 'hybrid'))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
