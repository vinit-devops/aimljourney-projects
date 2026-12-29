.read sql/settings.sql
-- Retrieve by shared words. Break ties by stable document ID.
CREATE TABLE candidates AS
WITH matches AS (
 SELECT q,id,verified,len(list_intersect(string_split(terms,' '),string_split(title,' '))) AS hits
 FROM 'queries.csv' CROSS JOIN 'articles.csv'
)
SELECT *,row_number() OVER (PARTITION BY q ORDER BY hits DESC,id) AS original
FROM matches WHERE hits > 0;

CREATE TABLE ranked AS
SELECT q,id,original,row_number() OVER
 (PARTITION BY q ORDER BY hits + boost * verified::INT DESC, id) AS final_rank
FROM candidates CROSS JOIN settings WHERE original <= depth;

-- Only the evaluator can see judgments. Keep misses in the denominator.
CREATE TABLE scores AS
SELECT j.q,relevant,coalesce(original,0) AS before_rank,coalesce(final_rank,0) AS after_rank,
 round(coalesce(1/log2(original+1),0),4) AS baseline_ndcg,
 round(coalesce(1/log2(final_rank+1),0),4) AS ndcg
FROM 'judgments.csv' j LEFT JOIN ranked r ON j.q=r.q AND j.relevant=r.id;
COPY (SELECT * FROM scores ORDER BY q) TO 'out/scores.csv' (HEADER);

COPY (
 SELECT label AS "check", IF(ok,'PASS','FAIL') AS result FROM (VALUES
 (1,'all queries are scored', (SELECT count(*)=3 AND count(DISTINCT q)=3 FROM scores)),
 (2,'the shortlist contains every relevant article', (SELECT min(before_rank)>0 FROM scores)),
 (3,'the boost improves mean NDCG', (SELECT avg(ndcg)>avg(baseline_ndcg) FROM scores)),
 (4,'no query gets worse', (SELECT min(ndcg-baseline_ndcg)>=0 FROM scores)),
 (5,'every first result solves the task', (SELECT min(after_rank)=1 AND max(after_rank)=1 FROM scores)),
 (6,'ranking preserves the candidate set', (SELECT count(*)=0 FROM
   (SELECT q,id FROM candidates CROSS JOIN settings WHERE original<=depth EXCEPT SELECT q,id FROM ranked)))
 ) t(seq,label,ok) ORDER BY seq
) TO 'out/checks.csv' (HEADER);
