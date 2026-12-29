COPY (SELECT attempt, idempotency_key, amount, answer FROM attempts ORDER BY attempt) TO STDOUT (FORMAT csv, HEADER);
