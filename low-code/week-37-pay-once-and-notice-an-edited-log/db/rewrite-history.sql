DO $$
DECLARE
  a record; v_previous text := 'start';
BEGIN
  UPDATE audit SET detail = 'pay-003 3.00 done' WHERE seq = 5;
  FOR a IN SELECT * FROM audit ORDER BY seq LOOP
    UPDATE audit SET previous = v_previous, hash = line_hash(a.seq, a.actor, a.action, a.detail, v_previous) WHERE seq = a.seq RETURNING hash INTO v_previous;
  END LOOP;
END $$;
