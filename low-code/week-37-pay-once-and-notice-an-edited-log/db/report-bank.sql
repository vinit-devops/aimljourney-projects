-- What the bank says and the ledger doesn't, or the other way round.
COPY (
  SELECT coalesce(b.reference, l.reference) AS reference, b.amount AS bank, l.amount AS ledger
  FROM bank b FULL JOIN (
    SELECT t.idempotency_key AS reference, sum(e.amount) AS amount FROM transfers t JOIN entries e ON e.transfer_id = t.id
    WHERE e.amount > 0 AND t.idempotency_key LIKE 'pay-%' GROUP BY t.idempotency_key) l USING (reference)
  WHERE b.amount IS DISTINCT FROM l.amount ORDER BY 1
) TO STDOUT (FORMAT csv, HEADER);
