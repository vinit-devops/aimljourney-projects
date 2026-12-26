-- Builds the caption each person sees from the edits that have reached them.
--
-- Nobody edits "the third word", because positions change while people work offline. An insert
-- names the word it follows. A delete marks a word and keeps its place, so that later edits
-- which point at it still work.
CREATE TABLE edits AS
SELECT *, regexp_extract(op, '\d+')::INT AS clock, regexp_extract(op, '[a-z]') AS author
FROM read_csv('fixtures/edits.csv', all_varchar = true);
CREATE TABLE arrivals AS FROM read_csv('fixtures/arrivals.csv', types = {'op': 'VARCHAR'});

-- What each person has after every arrival. The same edit arriving twice counts once.
CREATE TABLE seen AS
SELECT step.person, step.position AS step, e.*, min(a.position) AS arrived
FROM arrivals step JOIN arrivals a ON a.person = step.person AND a.position <= step.position
JOIN edits e ON e.op = a.op GROUP BY ALL;

-- Put the words in order. Two words that follow the same word: whatever reached this
-- person last comes first. It looks natural on every single screen.
CREATE TABLE placed AS
WITH RECURSIVE tree AS (
  SELECT person, step, op, word, [-arrived] AS place
  FROM seen WHERE action = 'insert' AND target IS NULL
  UNION ALL
  SELECT s.person, s.step, s.op, s.word, list_append(t.place, -s.arrived)
  FROM seen s JOIN tree t ON s.person = t.person AND s.step = t.step AND s.target = t.op
  WHERE s.action = 'insert'
)
SELECT t.*, EXISTS (FROM seen d WHERE d.person = t.person AND d.step = t.step
                    AND d.action = 'delete' AND d.target = t.op) AS deleted
FROM tree t;

CREATE TABLE screens AS
SELECT step.person, step.position AS step, step.op AS arrived,
       (SELECT string_agg(word, ' ' ORDER BY place) FROM placed p
        WHERE p.person = step.person AND p.step = step.position AND NOT deleted) AS caption,
       (SELECT count(*) FROM seen s WHERE s.person = step.person AND s.step = step.position AND s.action = 'insert')
       - (SELECT count(*) FROM placed p WHERE p.person = step.person AND p.step = step.position) AS waiting
FROM arrivals step;
COPY (FROM screens WHERE step >= 5 ORDER BY person, step) TO 'out/screens.csv' (HEADER);
