-- Everything a worker needs to continue after another worker died.
CREATE TABLE orders (
  id text PRIMARY KEY, amount int NOT NULL,
  state text NOT NULL DEFAULT 'running' CHECK (state IN ('running', 'done', 'cancelled')),
  owner text, token int NOT NULL DEFAULT 0, lease_until int NOT NULL DEFAULT 0
);
CREATE TABLE stock (item text PRIMARY KEY, free int NOT NULL CHECK (free >= 0));
CREATE TABLE checkpoints (             -- a step is finished when its row exists
  order_id text REFERENCES orders, step text, worker text NOT NULL, result text,
  PRIMARY KEY (order_id, step)
);
CREATE TABLE outbox (                  -- messages to send, written with the checkpoint
  id text PRIMARY KEY, order_id text, kind text, sent boolean NOT NULL DEFAULT false
);
CREATE TABLE refused (worker text, order_id text, reason text);

-- Take an order that nobody holds. Each take-over raises the token, so older holders can be told apart.
CREATE FUNCTION take_lease(which text, worker text, now int, lease int) RETURNS int LANGUAGE sql AS $$
  UPDATE orders SET owner = worker, token = token + 1, lease_until = now + lease
  WHERE id = which AND state = 'running' AND lease_until <= now RETURNING token
$$;

-- Save a finished step, its message and its effect on our own data in one transaction.
CREATE FUNCTION save_step(which text, with_token int, name text, outcome text) RETURNS void LANGUAGE plpgsql AS $$
DECLARE current orders;
BEGIN
  SELECT * INTO current FROM orders WHERE id = which FOR UPDATE;
  IF current.token <> with_token THEN
    RAISE EXCEPTION 'stale token % for %, the current one is %', with_token, which, current.token;
  END IF;
  IF current.state = 'cancelled' THEN RAISE EXCEPTION '% was cancelled', which; END IF;
  INSERT INTO checkpoints VALUES (which, name, current.owner, outcome);
  INSERT INTO outbox VALUES (which || '-' || name, which, name);
  IF name = 'reserve' THEN UPDATE stock SET free = free - 1 WHERE item = 'mug'; END IF;
  IF name = 'confirm' THEN UPDATE orders SET state = 'done' WHERE id = which; END IF;
END $$;

-- Cancelling stops later steps. It cannot undo a charge, so it asks for a refund instead.
CREATE FUNCTION cancel_order(which text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  UPDATE orders SET state = 'cancelled', token = token + 1 WHERE id = which AND state = 'running';
  IF NOT FOUND THEN RETURN; END IF;
  IF EXISTS (SELECT FROM checkpoints WHERE order_id = which AND step = 'reserve') THEN
    UPDATE stock SET free = free + 1 WHERE item = 'mug';
  END IF;
  IF EXISTS (SELECT FROM checkpoints WHERE order_id = which AND step = 'charge') THEN
    INSERT INTO outbox VALUES (which || '-refund', which, 'refund');
  END IF;
END $$;

INSERT INTO stock VALUES ('mug', 20);
INSERT INTO orders (id, amount) SELECT 'O' || lpad(n::text, 2, '0'), 10 * n FROM generate_series(1, 10) AS n;
