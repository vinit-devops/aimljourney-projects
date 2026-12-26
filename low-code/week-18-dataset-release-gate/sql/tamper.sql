-- Someone edits one label after signing.
COPY (SELECT * REPLACE (CASE WHEN id = 'E102' THEN 'bug' ELSE label END AS label) FROM read_csv('out/dataset-v2.csv', all_varchar = true) ORDER BY id)
TO 'out/dataset-v2.csv' (HEADER);
