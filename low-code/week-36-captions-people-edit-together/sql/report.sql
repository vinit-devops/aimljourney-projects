-- Checks the cleaned list, the transcripts, the shared caption and the three stores.
.read sql/merge.sql
.read sql/stores.sql

-- Everything is read as text, so a wrong type is found here and not hidden by the reader.
CREATE TABLE cleaned AS FROM read_csv('openrefine/cleaned.csv', all_varchar = true);
CREATE TABLE truth AS FROM read_csv('fixtures/truth.csv', all_varchar = true);
CREATE TABLE cells AS
SELECT 'cleaned' AS source, * FROM (UNPIVOT cleaned ON title, kind, language, recorded, seconds INTO NAME field VALUE value)
UNION ALL
SELECT 'truth', * FROM (UNPIVOT truth ON title, kind, language, recorded, seconds INTO NAME field VALUE value);
CREATE TABLE still_wrong AS
SELECT t.id, t.field, c.value AS cleaned, t.value AS should_be
FROM (FROM cells WHERE source = 'truth') t
LEFT JOIN (FROM cells WHERE source = 'cleaned') c USING (id, field)
WHERE c.value IS DISTINCT FROM t.value;
COPY (FROM still_wrong ORDER BY id, field) TO 'out/still_wrong.csv' (HEADER);

-- Character and word error rate: the fewest changes that turn what was heard into the reference,
-- divided by the length of the reference. For words, each different word becomes one letter, so
-- the same distance function can count words.
CREATE TABLE transcripts AS FROM read_csv('fixtures/transcripts.csv');
CREATE TABLE letters AS
SELECT media, word, chr(64 + row_number() OVER (PARTITION BY media ORDER BY word)::INT) AS letter
FROM (SELECT DISTINCT media, unnest(string_split(reference || ' ' || heard, ' ')) AS word FROM transcripts);
CREATE TABLE as_letters AS
SELECT t.media,
       (SELECT string_agg(l.letter, '' ORDER BY w.i) FROM (SELECT unnest(string_split(t.reference, ' ')) AS word, generate_subscripts(string_split(t.reference, ' '), 1) AS i) w JOIN letters l ON l.media = t.media AND l.word = w.word) AS reference,
       (SELECT string_agg(l.letter, '' ORDER BY w.i) FROM (SELECT unnest(string_split(t.heard, ' ')) AS word, generate_subscripts(string_split(t.heard, ' '), 1) AS i) w JOIN letters l ON l.media = t.media AND l.word = w.word) AS heard
FROM transcripts t;
CREATE TABLE quality AS
SELECT t.media, round(levenshtein(t.heard, t.reference) / length(t.reference), 3) AS character_error_rate,
       round(levenshtein(a.heard, a.reference) / length(a.reference), 3) AS word_error_rate,
       CASE WHEN word_error_rate > 0.10 THEN 'person' ELSE 'publish' END AS next_step, -- the limit is yours to choose
       t.reference, t.heard
FROM transcripts t JOIN as_letters a USING (media);
COPY (FROM quality ORDER BY media) TO 'out/transcripts.csv' (HEADER);

CREATE TABLE last_screens AS FROM screens QUALIFY step = max(step) OVER (PARTITION BY person);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'cleaning keeps every item exactly once',
        (SELECT count(*) = 24 AND count(DISTINCT id) = 24 AND bool_and(id IN (SELECT id FROM truth)) FROM cleaned)),
    (2, 'kind and language use only the agreed words',
        (SELECT bool_and(kind IN ('audio', 'image') AND language IN ('English', 'Hindi')) FROM cleaned)),
    (3, 'no item was recorded after the export date',
        (SELECT coalesce(bool_and(try_cast(recorded AS DATE) <= DATE '2026-12-26'), false) FROM cleaned)),
    (4, 'the cleaned list matches the sample a person checked',
        (SELECT count(*) = 0 FROM still_wrong)),
    (5, 'an edit that arrives before the word it follows waits for it',
        (SELECT count(*) > 0 FROM screens WHERE waiting > 0) AND (SELECT max(waiting) = 0 FROM last_screens)),
    (6, 'everyone ends with the same caption whatever order the edits came in',
        (SELECT count(*) = 3 AND count(DISTINCT caption) = 1 FROM last_screens)),
    (7, 'the three stores agree although changes reached them in different orders',
        (SELECT bool_and(n = 1) FROM (SELECT count(DISTINCT (version, tombstone, caption)) AS n FROM stores GROUP BY media))),
    (8, 'a deleted caption stays deleted in every store',
        (SELECT count(*) = 3 AND bool_and(tombstone AND caption IS NULL) FROM stores WHERE media = 'M07')),
    (9, 'transcripts with too many wrong words go to a person',
        (SELECT bool_and((word_error_rate > 0.10) = (next_step = 'person')) AND count(DISTINCT next_step) = 2 FROM quality))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
