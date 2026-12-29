COPY (SELECT run, count(*) AS delivered,
             count(*) FILTER (WHERE EXISTS (SELECT FROM deliveries e WHERE e.run < d.run AND (e.part, e.off) = (d.part, d.off))) AS delivered_before
      FROM deliveries d WHERE run <> 'replay' GROUP BY run ORDER BY run) TO STDOUT (FORMAT csv, HEADER);
