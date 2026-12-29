\set dead `cat /lab/out/dead-read.txt`
CREATE TEMP VIEW events AS -- every readable message in the topic, once per place
SELECT DISTINCT part, off, substring(body FROM '"order": "(\w+)"') AS order_id, substring(body FROM '"event": "(\w+)"') AS event FROM deliveries;
COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'after the crash Kafka delivers the morning again',
        (SELECT count(*) = 10 FROM deliveries a JOIN deliveries b USING (part, off) WHERE a.run = 'read-1' AND b.run = 'read-2')),
    (2, 'an event takes effect once however often it arrives',
        (SELECT count(*) = count(DISTINCT event) FROM shop.inbox)),
    (3, 'the payments match the till',
        (SELECT count(*) = 0 FROM till t FULL JOIN (SELECT order_id, sum(amount) AS paid FROM shop.payments GROUP BY order_id) p USING (order_id)
         WHERE t.paid IS DISTINCT FROM p.paid)),
    (4, 'all events of an order are in one partition',
        (SELECT bool_and(n = 1) FROM (SELECT count(DISTINCT part) AS n FROM events GROUP BY order_id) x)),
    (5, 'only the three broken messages are set aside',
        (SELECT array_agg(substring(body FROM 'E\d\d') ORDER BY body) FROM shop.dead) @> ARRAY['E13', 'E17', 'E21'] AND (SELECT count(*) = 3 FROM shop.dead)),
    (6, 'support can read the broken messages in their own topic',
        (SELECT count(*) = 3 AND bool_and(EXISTS (SELECT FROM shop.dead d
           WHERE (d.part, d.off, d.reason) = ((m->>'partition')::int, (m->>'offset')::bigint, m->>'reason') AND d.body = m->>'message'))
         FROM (SELECT regexp_replace(l, '^([^|]*[|]){3}', '')::jsonb AS m FROM string_to_table(:'dead', E'\n') l WHERE l LIKE 'Partition:%') x)),
    (7, 'the evening messages show up as lag before they are handled',
        (SELECT sum(last_message - last_done) = 4 FROM lag)),
    (8, 'a replay into empty tables ends with the same orders',
        (SELECT count(*) = 0 FROM (TABLE shop.orders EXCEPT TABLE replay.orders) x) AND (SELECT count(*) FROM shop.orders) = (SELECT count(*) FROM replay.orders))
  ) AS c(n, "check", ok) ORDER BY n
) TO STDOUT (FORMAT csv, HEADER);
