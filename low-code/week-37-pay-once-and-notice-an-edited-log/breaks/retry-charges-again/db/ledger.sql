-- A double-entry ledger: every transfer takes from one account exactly what it gives to another.
CREATE TABLE accounts (id text PRIMARY KEY, may_be_negative boolean NOT NULL);
CREATE TABLE transfers (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  idempotency_key text NOT NULL,
  request text NOT NULL -- nothing stops the same key from being used twice
);
CREATE TABLE entries (
  transfer_id bigint NOT NULL REFERENCES transfers,
  account text NOT NULL REFERENCES accounts,
  amount numeric(12, 2) NOT NULL CHECK (amount <> 0),
  PRIMARY KEY (transfer_id, account)
);

-- Checked when the transaction commits, so a half-written transfer can never be saved.
CREATE FUNCTION check_transfer() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (SELECT sum(amount) FROM entries WHERE transfer_id = NEW.transfer_id) <> 0 THEN
    RAISE EXCEPTION 'transfer % does not balance', NEW.transfer_id;
  END IF;
  IF NOT (SELECT may_be_negative FROM accounts WHERE id = NEW.account)
     AND (SELECT sum(amount) FROM entries WHERE account = NEW.account) < 0 THEN
    RAISE EXCEPTION 'not enough money in %', NEW.account;
  END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER transfer_is_valid AFTER INSERT ON entries
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_transfer();

\ir pay-function.sql

INSERT INTO accounts VALUES ('opening', true), ('shop-books', false), ('shop-music', false),
  ('customer-ana', false), ('customer-ben', false), ('customer-cho', false);
SELECT pay('open-ana', 'opening', 'customer-ana', 500), pay('open-ben', 'opening', 'customer-ben', 200),
       pay('open-cho', 'opening', 'customer-cho', 100), pay('open-books', 'opening', 'shop-books', 1000) \g /dev/null
