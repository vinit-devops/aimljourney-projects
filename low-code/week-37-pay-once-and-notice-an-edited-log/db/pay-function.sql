-- The same key with the same request returns the first answer. The same key with another request is an error.
CREATE FUNCTION pay(p_key text, p_payer text, p_payee text, p_amount numeric) RETURNS text LANGUAGE plpgsql AS $$
DECLARE
  v_request text := concat_ws(' ', p_payer, p_payee, p_amount::numeric(12, 2));
  v_id bigint;
  v_first text;
BEGIN
  INSERT INTO transfers (idempotency_key, request) VALUES (p_key, v_request)
    ON CONFLICT (idempotency_key) DO NOTHING RETURNING id INTO v_id;
  IF v_id IS NULL THEN
    SELECT request INTO v_first FROM transfers WHERE idempotency_key = p_key;
    IF v_first <> v_request THEN
      RAISE EXCEPTION 'key was used for another request';
    END IF;
    RETURN 'already done';
  END IF;
  INSERT INTO entries VALUES (v_id, p_payer, -p_amount), (v_id, p_payee, p_amount);
  SET CONSTRAINTS transfer_is_valid IMMEDIATE;
  SET CONSTRAINTS transfer_is_valid DEFERRED;
  RETURN 'done';
END $$;
