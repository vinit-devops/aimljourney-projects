-- Three stores receive the same changes in different orders: the library, the search index and
-- the subtitle files. The rule below decides what each one holds at the end.
CREATE TABLE changes AS FROM read_csv('fixtures/changes.csv');
CREATE TABLE deliveries AS FROM read_csv('fixtures/deliveries.csv');

-- The highest version wins, whatever arrived last. A delete is a version too. It leaves a
-- tombstone: the id and the version, without the caption.
CREATE TABLE stores AS
SELECT d.store, c.media, max(c.version) AS version, arg_max(c.action, c.version) = 'delete' AS tombstone,
       CASE WHEN arg_max(c.action, c.version) = 'save' THEN arg_max(c.caption, c.version) END AS caption
FROM deliveries d JOIN changes c USING (event)
-- "Deleted means deleted, so why keep anything?" Forget everything up to and including the delete,
-- unless nothing came after it.
WHERE d.position > coalesce((SELECT max(x.position) FROM deliveries x JOIN changes y USING (event)
                             WHERE x.store = d.store AND y.media = c.media AND y.action = 'delete'
                               AND EXISTS (FROM deliveries l JOIN changes m USING (event)
                                           WHERE l.store = d.store AND m.media = c.media AND l.position > x.position)), 0)
GROUP BY ALL;
COPY (FROM stores ORDER BY media, store) TO 'out/stores.csv' (HEADER);
