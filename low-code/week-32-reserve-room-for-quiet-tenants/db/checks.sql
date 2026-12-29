COPY (
 SELECT label AS "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result
 FROM (VALUES
 (1,'FIFO misses the desk entirely', (SELECT count(*) = 0 FROM jobs JOIN fifo USING(id) WHERE tenant='desk')),
 (2,'all four slots are used', (SELECT count(*) = 4 FROM jobs WHERE claimed)),
 (3,'both desk requests finish by their deadline', (SELECT count(*) = 2 FROM jobs WHERE claimed AND tenant='desk' AND deadline >= 11)),
 (4,'no abandoned request runs', NOT EXISTS (SELECT FROM jobs WHERE claimed AND deadline <= 10)),
 (5,'no exhausted retry runs', NOT EXISTS (SELECT FROM jobs WHERE claimed AND retries > 1)),
 (6,'claimed jobs leave the ready queue', NOT EXISTS (SELECT FROM eligible JOIN jobs USING(id) WHERE claimed))
 ) t(seq,label,ok) ORDER BY seq
) TO STDOUT CSV HEADER;
