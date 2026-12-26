-- Finds each value by its position on the page: on the same line to the right of its label, or just below it.
CREATE TABLE words AS FROM read_csv('fixtures/words.csv', types = {'word': 'VARCHAR'});
CREATE TABLE found AS
SELECT l.invoice, l.source, CASE WHEN l.word = 'Subtotal' THEN 'total' ELSE lower(l.word) END AS field, v.word AS value, v.x, v.y, least(l.confidence, v.confidence) AS confidence
FROM words l JOIN words v ON v.invoice = l.invoice AND v.source = l.source AND v.word <> l.word
WHERE l.word IN ('Number', 'Net', 'VAT', 'Total', 'Subtotal') AND v.word NOT IN ('Number', 'Net', 'VAT', 'Total', 'Subtotal')
  AND ((abs(v.y - l.y) <= 8 AND v.x > l.x) OR (abs(v.x - l.x) <= 40 AND v.y - l.y BETWEEN 9 AND 30))
QUALIFY row_number() OVER (PARTITION BY l.invoice, l.source, l.word ORDER BY abs(v.y - l.y) > 8, abs(v.x - l.x) + abs(v.y - l.y)) = 1;
COPY (FROM found ORDER BY invoice, source, y) TO 'out/found.csv' (HEADER);

-- One row per invoice and source, ready for the flow. Missing values stay empty.
CREATE TABLE reads AS
SELECT invoice, source, max(value) FILTER (field = 'number') AS number,
       try_cast(max(value) FILTER (field = 'net') AS DECIMAL(10, 2)) AS net, try_cast(max(value) FILTER (field = 'vat') AS DECIMAL(10, 2)) AS vat,
       try_cast(max(value) FILTER (field = 'total') AS DECIMAL(10, 2)) AS total, min(confidence) AS confidence
FROM found GROUP BY ALL;
CREATE TABLE judged AS
SELECT *, coalesce(net + vat = total, false) AS adds_up,
       coalesce(least(abs(vat - net * 0.20), abs(vat - net * 0.05), abs(vat)) <= 0.01, false) AS known_rate
FROM reads;
COPY (
  SELECT i.invoice, t.source IS NOT NULL AS has_text, coalesce(t.adds_up AND t.known_rate, false) AS text_ok,
         m.source IS NOT NULL AS has_image, coalesce(m.adds_up, false) AS image_adds_up, coalesce(m.known_rate, false) AS image_known_rate,
         coalesce(m.confidence, 0) AS image_confidence, t.number AS text_number, t.total AS text_total, m.number AS image_number, m.total AS image_total
  FROM (SELECT DISTINCT invoice FROM words) i
  LEFT JOIN judged t ON t.invoice = i.invoice AND t.source = 'text' LEFT JOIN judged m ON m.invoice = i.invoice AND m.source = 'image'
  ORDER BY i.invoice
) TO 'out/candidates.csv' (HEADER);
