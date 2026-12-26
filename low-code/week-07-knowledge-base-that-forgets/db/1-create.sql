-- The source of truth. Every change to a document also writes one line to the outbox, in the same transaction.
CREATE TABLE documents (
  doc text PRIMARY KEY, number int UNIQUE, tenant text NOT NULL, groups text[] NOT NULL, text text NOT NULL,
  vector json NOT NULL, version int NOT NULL DEFAULT 1, deleted boolean NOT NULL DEFAULT false);
CREATE TABLE outbox (seq int GENERATED ALWAYS AS IDENTITY PRIMARY KEY, event json NOT NULL, delivered_at timestamptz);
CREATE TABLE rounds (round int GENERATED ALWAYS AS IDENTITY, at timestamptz DEFAULT now());

CREATE FUNCTION next_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  NEW.version := OLD.version + 1;
  RETURN NEW;
END $$;
CREATE TRIGGER count_versions BEFORE UPDATE ON documents FOR EACH ROW EXECUTE FUNCTION next_version();

-- A deleted document leaves a tombstone: its id and version stay, its text and groups don't.
CREATE FUNCTION announce() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO outbox (event) VALUES (json_build_object(
    'id', NEW.number, 'vector', NEW.vector,
    'payload', json_build_object('doc', NEW.doc, 'version', NEW.version, 'tenant', NEW.tenant, 'deleted', NEW.deleted,
      'groups', CASE WHEN NEW.deleted THEN '[]' ELSE to_json(NEW.groups) END,
      'text', CASE WHEN NEW.deleted THEN '' ELSE NEW.text END)));
  RETURN NULL;
END $$;
CREATE TRIGGER fill_outbox AFTER INSERT OR UPDATE ON documents FOR EACH ROW EXECUTE FUNCTION announce();

-- The four numbers of a vector stand for travel, money, equipment and "anything".
INSERT INTO documents (doc, number, tenant, groups, text, vector) VALUES
  ('n1', 1, 'north', '{staff}',   'Travel costs are paid back within 14 days.',         '[1, 0.4, 0, 0.1]'),
  ('n2', 2, 'north', '{finance}', 'The travel budget for next year is 40,000 euros.',   '[0.9, 0.6, 0, 0.1]'),
  ('n3', 3, 'north', '{staff}',   'Book trains through the travel desk.',               '[1, 0, 0, 0.1]'),
  ('n4', 4, 'north', '{staff}',   'Laptops are replaced every four years.',             '[0, 0, 1, 0.1]'),
  ('n5', 5, 'north', '{board}',   'The travel division will be sold in May.',           '[0.9, 0.5, 0, 0.1]'),
  ('n6', 6, 'north', '{staff}',   'Send the travel form by fax.',                       '[1, 0.2, 0, 0.1]'),
  ('n7', 7, 'north', '{staff}',   'A manager approves every trip.',                     '[1, 0.1, 0, 0.1]'),
  ('s1', 8, 'south', '{staff}',   'Travel costs are paid back within 30 days.',         '[1, 0.4, 0, 0.1]'),
  ('s2', 9, 'south', '{staff}',   'Fly economy class on short trips.',                  '[1, 0.1, 0.1, 0.1]'),
  ('s3', 10, 'south', '{finance}', 'The travel insurance costs 12,000 euros.',          '[0.8, 0.7, 0, 0.1]'),
  ('s4', 11, 'south', '{staff}',  'Laptops are replaced every three years.',            '[0, 0, 1, 0.1]');
