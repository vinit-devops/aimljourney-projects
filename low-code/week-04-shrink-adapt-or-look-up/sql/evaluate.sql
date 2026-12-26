-- Runs a small text classifier in SQL, then shrinks it, adapts it and helps it with a glossary.

-- 1. The gate. Compare every model file with the hash recorded when it was approved.
CREATE TABLE manifest AS SELECT * FROM read_csv('model/manifest.csv');
CREATE TABLE gate AS
SELECT m.file, m.sha256 = sha256(t.content) AS matches,
       m.made_for_base IS NULL OR m.made_for_base = (SELECT sha256(content) FROM read_text('model/base_weights.csv')) AS fits_base
FROM manifest m LEFT JOIN read_text('model/*.csv') t ON parse_filename(t.filename) = m.file;
COPY (FROM gate ORDER BY file) TO 'out/gate.csv' (HEADER);

-- 2. The model: one weight for each word and class. The highest total wins.
CREATE TABLE base AS
UNPIVOT (FROM read_csv('model/base_weights.csv')) ON danger, fault, question INTO NAME class VALUE weight;
CREATE TABLE adapter AS -- two small tables multiplied together: a low-rank adapter
SELECT w.word, c.class, sum(w.v * c.v) AS weight
FROM (UNPIVOT (FROM read_csv('model/adapter_words.csv')) ON r1, r2 INTO NAME rank VALUE v) w
JOIN (UNPIVOT (FROM read_csv('model/adapter_classes.csv')) ON danger, fault, question INTO NAME class VALUE v) c USING (rank)
GROUP BY ALL;

-- 3. Quantize: keep a small whole number for each weight and one scale for each class.
CREATE TABLE shrunk AS
WITH scales AS (
  SELECT class, bits, max(abs(weight)) / (2 ** (bits - 1) - 1) AS scale
  FROM base, unnest([8, 4, 2]) AS b(bits) GROUP BY class, bits)
SELECT word, class, bits, round(weight / scale)::INT AS stored, stored * scale AS weight, abs(base.weight - stored * scale) AS error
FROM base JOIN scales USING (class);

CREATE TABLE options AS
SELECT '1 full weights' AS option, word, class, weight, false AS glossary FROM base
UNION ALL SELECT '2 shrunk to 8 bits', word, class, weight, false FROM shrunk WHERE bits = 8
UNION ALL SELECT '3 shrunk to 4 bits', word, class, weight, false FROM shrunk WHERE bits = 4
UNION ALL SELECT '4 shrunk to 2 bits', word, class, weight, false FROM shrunk WHERE bits = 2
UNION ALL SELECT '5 full weights and adapter', word, class, base.weight + adapter.weight, false FROM base JOIN adapter USING (word, class)
UNION ALL SELECT '6 4 bits and glossary', word, class, weight, true FROM shrunk WHERE bits = 4;

-- 4. Words of each message, as written and after looking new words up in the glossary.
CREATE TABLE messages AS SELECT * FROM read_csv('fixtures/messages.csv');
CREATE TABLE words AS
WITH w AS (SELECT id, unnest(string_split(text, ' ')) AS word FROM messages)
SELECT id, word, false AS glossary FROM w
UNION ALL
SELECT id, coalesce(g.known_word, w.word), true FROM w LEFT JOIN read_csv('fixtures/glossary.csv') g ON g.new_word = w.word;

CREATE TABLE answers AS
SELECT option, id, arg_max(class, total ORDER BY class) AS answer FROM (
  SELECT o.option, w.id, o.class, sum(o.weight) AS total
  FROM words w JOIN options o ON o.word = w.word AND o.glossary = w.glossary GROUP BY ALL
) GROUP BY ALL;

-- 5. Size counts only the stored weights and scales, not the word list.
CREATE TABLE sizes(option VARCHAR, bytes INT);
INSERT INTO sizes
SELECT * FROM (
  WITH n AS (SELECT count(*) AS weights, count(DISTINCT word) AS words FROM base)
  SELECT '1 full weights', weights * 4 FROM n
  UNION ALL SELECT '2 shrunk to 8 bits', weights + 12 FROM n
  UNION ALL SELECT '3 shrunk to 4 bits', weights // 2 + 12 FROM n
  UNION ALL SELECT '4 shrunk to 2 bits', weights // 4 + 12 FROM n
  UNION ALL SELECT '5 full weights and adapter', weights * 4 + (words * 2 + 2 * 3) * 4 FROM n
  UNION ALL SELECT '6 4 bits and glossary', weights // 2 + 12 FROM n);

CREATE TABLE result AS
SELECT option, bytes, round(100 * avg((answer = label)::INT) FILTER (test = 'usual words'), 1) AS usual_words_pct,
       round(100 * avg((answer = label)::INT) FILTER (test = 'new words'), 1) AS new_words_pct,
       round(100 * avg((answer = label)::INT) FILTER (test = 'later words'), 1) AS later_words_pct
FROM answers JOIN messages USING (id) JOIN sizes USING (option) GROUP BY option, bytes;
COPY (FROM result ORDER BY option) TO 'out/options.csv' (HEADER);
COPY (SELECT bits, count(DISTINCT stored) AS different_values, round(max(error), 4) AS largest_error, round(avg(error), 4) AS average_error
      FROM shrunk GROUP BY bits ORDER BY bits DESC) TO 'out/rounding.csv' (HEADER);
COPY (SELECT id, test, text, label, answer FROM answers JOIN messages USING (id)
      WHERE option = '3 shrunk to 4 bits' AND label = 'danger' AND answer <> 'danger' ORDER BY id) TO 'out/missed_dangers_4_bits.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every model file matches the manifest', (SELECT count(*) = 3 AND bool_and(matches) FROM gate)),
    (2, 'the adapter was made for exactly these base weights', (SELECT bool_and(fits_base) FROM gate)),
    (3, '8 bits give the same answers as full weights',
        (SELECT count(*) = 0 FROM answers a JOIN answers b USING (id) WHERE a.option LIKE '1%' AND b.option LIKE '2%' AND a.answer <> b.answer)),
    (4, '4 bits lose less than two points on the usual words',
        (SELECT (SELECT usual_words_pct FROM result WHERE option LIKE '1%') - usual_words_pct < 2 FROM result WHERE option LIKE '3%')),
    (5, '2 bits fall to guessing on new words', (SELECT new_words_pct < 40 FROM result WHERE option LIKE '4%')),
    (6, 'the adapter learns the new words but forgets some usual ones',
        (SELECT new_words_pct >= 95 AND usual_words_pct < (SELECT usual_words_pct FROM result WHERE option LIKE '1%') - 5 FROM result WHERE option LIKE '5%')),
    (7, 'the adapter does not help with words that appeared later',
        (SELECT later_words_pct < 50 FROM result WHERE option LIKE '5%')),
    (8, 'a word that appeared later is handled as soon as the glossary has it',
        (SELECT later_words_pct >= 75 FROM result WHERE option LIKE '6%'))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
