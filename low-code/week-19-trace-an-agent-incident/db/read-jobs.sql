\copy (SELECT * FROM jobs ORDER BY sent_ms, message_id) TO STDOUT WITH (FORMAT csv, HEADER)
