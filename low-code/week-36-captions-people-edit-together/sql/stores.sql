-- Three stores receive the same changes in different orders: the library, the search index and
-- the subtitle files. The rule below decides what each one holds at the end.
CREATE TABLE changes AS FROM read_csv('fixtures/changes.csv');
CREATE TABLE deliveries AS FROM read_csv('fixtures/deliveries.csv');

-- The highest version wins, whatever arrived last. A delete is a version too. It leaves a
-- tombstone: the id and the version, without the caption.
CREATE TABLE stores AS
SELECT d.store, c.media, max(c.version) AS version, arg_max(c.action, c.version) = 'delete' AS tombstone,
       CASE WHEN arg_max(c.action, c.version) = 'save' THEN arg_max(c.caption, c.version) END AS caption
FROM deliveries d JOIN changes c USING (event) GROUP BY ALL;
COPY (FROM stores ORDER BY media, store) TO 'out/stores.csv' (HEADER);
