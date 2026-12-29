COPY (SELECT part AS partition, last_message, last_done, last_message - last_done AS waiting FROM lag ORDER BY part) TO STDOUT (FORMAT csv, HEADER);
