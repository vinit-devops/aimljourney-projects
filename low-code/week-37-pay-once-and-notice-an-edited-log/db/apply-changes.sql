-- Only allowed changes move money, and every decision is written down.
DO $$
DECLARE
  c record;
BEGIN
  FOR c IN SELECT * FROM changes ORDER BY id LOOP
    IF c.allowed THEN
      PERFORM pay('change-' || c.id, c.payer, c.payee, c.amount);
    END IF;
    PERFORM write_audit(c.requested_by, 'change', c.id || ' ' || c.kind || ' ' || c.amount || CASE WHEN c.allowed THEN ' allowed' ELSE ' refused: ' || c.reasons END);
  END LOOP;
END $$;
