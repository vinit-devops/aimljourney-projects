-- Prints the changes that the search index hasn't confirmed yet.
COPY (SELECT seq, event FROM outbox WHERE delivered_at IS NULL ORDER BY seq) TO STDOUT (FORMAT csv, HEADER);
