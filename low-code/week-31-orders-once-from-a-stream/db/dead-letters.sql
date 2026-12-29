COPY (SELECT key, reason, body AS message FROM shop.dead ORDER BY key, part, off) TO STDOUT (FORMAT csv, HEADER);
