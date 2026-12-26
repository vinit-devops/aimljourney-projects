-- Prints the first eleven changes again, as if a stuck queue delivered them days late.
COPY (SELECT seq, event FROM outbox WHERE seq <= 11 ORDER BY seq) TO STDOUT (FORMAT csv, HEADER);
