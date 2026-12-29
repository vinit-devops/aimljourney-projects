-- The source of truth. Every change also writes one row to change_log, in the same transaction.
CREATE TABLE customers (id text PRIMARY KEY, tenant text NOT NULL, email text NOT NULL);
CREATE TABLE documents (id int PRIMARY KEY, tenant text NOT NULL, customer text NOT NULL REFERENCES customers ON DELETE CASCADE,
                        title text NOT NULL, tier text, topic real[] NOT NULL);
CREATE TABLE change_log (seq bigserial PRIMARY KEY, document int NOT NULL, op text NOT NULL, tenant text, customer text, title text, plan text, topic real[]);

CREATE FUNCTION log_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    INSERT INTO change_log (document, op) VALUES (OLD.id, 'delete');
    RETURN OLD;
  END IF;
  INSERT INTO change_log (document, op, tenant, customer, title, plan, topic)
  VALUES (NEW.id, 'put', NEW.tenant, NEW.customer, NEW.title, NEW.tier, NEW.topic);
  RETURN NEW;
END $$;
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON documents FOR EACH ROW EXECUTE FUNCTION log_change();

INSERT INTO customers SELECT 'C' || n, CASE WHEN n % 2 = 1 THEN 'acme' ELSE 'bolt' END, 'c' || n || '@shop.example' FROM generate_series(1, 6) n;
INSERT INTO documents (id, tenant, customer, title, tier, topic) VALUES
  (1, 'acme', 'C1', 'Your invoice for June', 'basic', '{1,0,0}'),
  (2, 'bolt', 'C2', 'Refund for order 402', 'basic', '{0.9,0.3,0}'),
  (3, 'acme', 'C3', 'Parcel 403 is late', 'basic', '{0.1,1,0}'),
  (4, 'bolt', 'C4', 'New address for June', 'basic', '{0,0.4,1}'),
  (5, 'acme', 'C5', 'Your invoice for July', 'gold', '{1,0,0}'),
  (6, 'bolt', 'C6', 'Refund for order 406', 'basic', '{0.9,0.3,0}'),
  (7, 'acme', 'C1', 'Parcel 407 is late', 'basic', '{0.1,1,0}'),
  (8, 'bolt', 'C2', 'New address for July', 'basic', '{0,0.4,1}'),
  (9, 'acme', 'C3', 'Your invoice for May', 'basic', '{1,0,0}'),
  (10, 'bolt', 'C4', 'Refund for order 410', 'gold', '{0.9,0.3,0}'),
  (11, 'acme', 'C5', 'Parcel 411 is late', 'basic', '{0.1,1,0}'),
  (12, 'bolt', 'C6', 'New address for May', 'basic', '{0,0.4,1}'),
  (13, 'acme', 'C1', 'Your invoice for June', 'basic', '{1,0,0}'),
  (14, 'bolt', 'C2', 'Refund for order 414', 'basic', '{0.9,0.3,0}'),
  (15, 'acme', 'C3', 'Parcel 415 is late', 'gold', '{0.1,1,0}'),
  (16, 'bolt', 'C4', 'New address for June', 'basic', '{0,0.4,1}'),
  (17, 'acme', 'C5', 'Your invoice for July', 'basic', '{1,0,0}'),
  (18, 'bolt', 'C6', 'Refund for order 418', 'basic', '{0.9,0.3,0}'),
  (19, 'acme', 'C1', 'Parcel 419 is late', 'basic', '{0.1,1,0}'),
  (20, 'bolt', 'C2', 'New address for July', 'gold', '{0,0.4,1}'),
  (21, 'acme', 'C3', 'Your invoice for May', 'basic', '{1,0,0}'),
  (22, 'bolt', 'C4', 'Refund for order 422', 'basic', '{0.9,0.3,0}'),
  (23, 'acme', 'C5', 'Parcel 423 is late', 'basic', '{0.1,1,0}'),
  (24, 'bolt', 'C6', 'New address for May', 'basic', '{0,0.4,1}');
UPDATE documents SET title = 'Parcel 403 has arrived' WHERE id = 3;
DELETE FROM documents WHERE id = 8;
