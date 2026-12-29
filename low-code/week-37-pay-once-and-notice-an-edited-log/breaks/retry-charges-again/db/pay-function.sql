-- Every request becomes a new transfer, also when it is a retry.
CREATE FUNCTION pay(p_key text, p_payer text, p_payee text, p_amount numeric) RETURNS text LANGUAGE plpgsql AS $$
DECLARE
  v_id bigint;
BEGIN
  INSERT INTO transfers (idempotency_key, request) VALUES (p_key, concat_ws(' ', p_payer, p_payee, p_amount::numeric(12, 2))) RETURNING id INTO v_id;
  INSERT INTO entries VALUES (v_id, p_payer, -p_amount), (v_id, p_payee, p_amount);
  SET CONSTRAINTS transfer_is_valid IMMEDIATE;
  SET CONSTRAINTS transfer_is_valid DEFERRED;
  RETURN 'done';
END $$;
