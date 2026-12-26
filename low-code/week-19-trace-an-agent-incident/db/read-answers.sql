\copy (SELECT * FROM answers ORDER BY answer_id) TO STDOUT WITH (FORMAT csv, HEADER)
