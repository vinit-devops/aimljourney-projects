CREATE TABLE attempts (attempt int PRIMARY KEY, idempotency_key text, payer text, payee text, amount numeric, note text, answer text);
\copy attempts (attempt, idempotency_key, payer, payee, amount, note) FROM '/lab/fixtures/payments.csv' CSV HEADER
CREATE TABLE bank (reference text PRIMARY KEY, amount numeric);
\copy bank FROM '/lab/fixtures/bank.csv' CSV HEADER

DO $$
DECLARE
  a record; v_answer text;
BEGIN
  FOR a IN SELECT * FROM attempts ORDER BY attempt LOOP
    BEGIN
      v_answer := pay(a.idempotency_key, a.payer, a.payee, a.amount);
    EXCEPTION WHEN raise_exception THEN
      v_answer := 'refused: ' || SQLERRM;
    END;
    UPDATE attempts SET answer = v_answer WHERE attempt = a.attempt;
    PERFORM write_audit('payments', 'payment', a.idempotency_key || ' ' || a.amount || ' ' || v_answer);
  END LOOP;
END $$;
