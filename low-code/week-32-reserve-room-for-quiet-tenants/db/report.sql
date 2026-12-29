COPY (SELECT id,tenant,deadline,retries,id IN (SELECT id FROM fifo) AS fifo,claimed
 FROM jobs ORDER BY id) TO STDOUT CSV HEADER;
