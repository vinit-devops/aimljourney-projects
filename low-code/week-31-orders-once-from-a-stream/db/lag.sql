-- Lag: the last message in each partition compared with the last one the shop has handled.
\set printed `cat /lab/out/audit.txt`
INSERT INTO lag
SELECT a.part, a.last_message, coalesce(d.last_done, -1)
FROM (SELECT substr(split_part(line, '|', 1), 11)::int AS part, max(substr(split_part(line, '|', 2), 8)::bigint) AS last_message
      FROM string_to_table(:'printed', E'\n') AS line WHERE line LIKE 'Partition:%' GROUP BY 1) a
LEFT JOIN (SELECT part, max(off) AS last_done FROM deliveries GROUP BY part) d USING (part);
