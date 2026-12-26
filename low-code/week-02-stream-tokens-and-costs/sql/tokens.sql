-- Token pieces, sampling and cost. Everything here is arithmetic, so it gives the same answer every time.
CREATE TABLE vocabulary AS SELECT piece FROM read_csv('fixtures/vocabulary.csv', header = true, all_varchar = true);
CREATE TABLE texts AS SELECT * FROM read_csv('fixtures/texts.csv', header = true);

-- Cut each text into the longest known pieces, left to right. Unknown letters stand alone.
CREATE TABLE pieces AS
WITH RECURSIVE cut(id, n, rest, piece) AS (
  SELECT id, 0, text, '' FROM texts
  UNION ALL
  SELECT id, n + 1, substr(rest, length(next) + 1), next FROM (
    SELECT id, n, rest, coalesce(
      (SELECT arg_max(piece, length(piece)) FROM vocabulary WHERE starts_with(rest, piece)), rest[1]) AS next
    FROM cut WHERE rest <> '')
)
SELECT id, n, piece FROM cut WHERE n > 0;
COPY (SELECT id, any_value(note) AS note, any_value(length(text)) AS characters, count(*) AS tokens,
             round(any_value(length(text)) / count(*), 1) AS characters_per_token, string_agg(piece, '|' ORDER BY n) AS pieces
      FROM pieces JOIN texts USING (id) GROUP BY id ORDER BY id) TO 'out/tokens.csv' (HEADER);

-- Temperature divides the scores before softmax. Top-p then keeps the smallest set that reaches 90%.
CREATE TABLE odds AS
WITH scaled AS (
  SELECT word, t AS temperature, exp(logit / t) AS weight
  FROM read_csv('fixtures/next_word.csv'), unnest([0.2, 0.7, 1.0, 1.5]) AS x(t)
), p AS (SELECT word, temperature, weight / sum(weight) OVER (PARTITION BY temperature) AS probability FROM scaled)
SELECT *, coalesce(sum(probability) OVER (PARTITION BY temperature ORDER BY probability DESC
           ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0) < 0.90 AS kept
FROM p;
COPY (SELECT temperature, word, round(probability, 4) AS probability, kept AS kept_by_top_p,
             CASE WHEN kept THEN round(probability / sum(probability) FILTER (kept) OVER (PARTITION BY temperature), 4) ELSE 0 END AS after_top_p
      FROM odds ORDER BY temperature, probability DESC) TO 'out/sampling.csv' (HEADER);

-- Price each request, and count the tokens a model must process with and without a KV cache.
CREATE TABLE price AS SELECT * FROM read_csv('fixtures/prices.csv');
CREATE TABLE costs AS
SELECT id, name, new_input_tokens + cached_input_tokens AS input_tokens, output_tokens,
       (new_input_tokens * (SELECT usd_per_million FROM price WHERE item = 'new_input')
        + cached_input_tokens * (SELECT usd_per_million FROM price WHERE item = 'cached_input')
        + output_tokens * (SELECT usd_per_million FROM price WHERE item = 'output')) / 1000 AS usd_per_1000,
       input_tokens + output_tokens - 1 AS processed_with_kv_cache,
       input_tokens * output_tokens + output_tokens * (output_tokens - 1) // 2 AS processed_without
FROM read_csv('fixtures/requests.csv');
COPY (SELECT * REPLACE (round(usd_per_1000, 2) AS usd_per_1000) FROM costs ORDER BY id) TO 'out/costs.csv' (HEADER);

COPY (
  SELECT "check", ok FROM (VALUES
    (6, 'the pieces join back into the original text',
        (SELECT bool_and(joined = text) FROM (SELECT id, string_agg(piece, '' ORDER BY n) AS joined FROM pieces GROUP BY id) JOIN texts USING (id))),
    (7, 'probabilities add up to one at every temperature',
        (SELECT bool_and(abs(total - 1) < 1e-9) FROM (SELECT sum(probability) AS total FROM odds GROUP BY temperature))),
    (8, 'a higher temperature gives unlikely words more chance',
        (SELECT list(p ORDER BY temperature) = list(p ORDER BY p) FROM (SELECT temperature, min(probability) AS p FROM odds GROUP BY temperature))),
    (9, 'reusing a cached prefix costs less than sending it again',
        (SELECT (SELECT usd_per_1000 FROM costs WHERE id = 'D') < (SELECT usd_per_1000 FROM costs WHERE id = 'C')))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/math_checks.csv' (HEADER);
