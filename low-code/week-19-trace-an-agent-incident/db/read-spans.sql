\copy (SELECT * FROM spans ORDER BY start_ms, span_id) TO STDOUT WITH (FORMAT csv, HEADER)
