CREATE SCHEMA :where;
SET search_path = :where;

-- The inbox remembers which events took effect. Its primary key decides what "the same message" means.
CREATE TABLE inbox (
  event text,
  part int,
  off bigint,
  PRIMARY KEY (part, off)
);
CREATE TABLE orders (id text PRIMARY KEY, state text NOT NULL, amount numeric NOT NULL);
CREATE TABLE payments (part int, off bigint, order_id text NOT NULL REFERENCES orders, amount numeric NOT NULL CHECK (amount > 0));
CREATE TABLE dead (part int, off bigint, key text, body text, reason text NOT NULL, PRIMARY KEY (part, off));

-- Which event may follow which state. Edit this table to change the rules.
CREATE TABLE allowed (type text, from_state text, to_state text, PRIMARY KEY (type, from_state));
INSERT INTO allowed VALUES
  ('placed', 'none', 'placed'),
  ('paid', 'placed', 'paid'),
  ('paid', 'paid', 'paid'), -- customers may pay in parts
  ('shipped', 'paid', 'shipped'),
  ('cancelled', 'placed', 'cancelled');
RESET search_path;
