COPY (SELECT account, sum(amount) AS balance FROM entries GROUP BY account ORDER BY account) TO STDOUT (FORMAT csv, HEADER);
