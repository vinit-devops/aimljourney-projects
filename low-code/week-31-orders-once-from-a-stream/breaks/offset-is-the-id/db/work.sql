-- One batch in one transaction: either all of its effects are saved or none.
BEGIN;
SET LOCAL search_path = :where, public;

-- Kafka prints Partition:0|Offset:3|key|message
CREATE TEMP TABLE batch ON COMMIT DROP AS
SELECT substr(split_part(line, '|', 1), 11)::int AS part, substr(split_part(line, '|', 2), 8)::bigint AS off,
       split_part(line, '|', 3) AS key, regexp_replace(line, '^([^|]*[|]){3}', '') AS body
FROM string_to_table(:'printed', E'\n') AS line WHERE line LIKE 'Partition:%';
INSERT INTO deliveries SELECT :'run', * FROM batch;

DO $$
DECLARE
  m record; b jsonb; now_state text; next_state text;
BEGIN
  -- Kafka promises an order only inside one partition, so that is the order we follow.
  FOR m IN SELECT * FROM batch ORDER BY part, off LOOP
    IF NOT pg_input_is_valid(m.body, 'jsonb') THEN
      INSERT INTO dead VALUES (m.part, m.off, m.key, m.body, 'not valid JSON') ON CONFLICT DO NOTHING;
      CONTINUE;
    END IF;
    b := m.body::jsonb;
    IF b->>'type' IN ('placed', 'paid') AND jsonb_typeof(b->'amount') IS DISTINCT FROM 'number' THEN
      INSERT INTO dead VALUES (m.part, m.off, m.key, m.body, 'amount is not a number') ON CONFLICT DO NOTHING;
      CONTINUE;
    END IF;

    -- Seen before? Then it already took effect.
    CONTINUE WHEN EXISTS (SELECT FROM inbox WHERE (part, off) = (m.part, m.off));

    SELECT state INTO now_state FROM orders WHERE id = b->>'order';
    now_state := coalesce(now_state, 'none');
    SELECT to_state INTO next_state FROM allowed WHERE type = b->>'type' AND from_state = now_state;
    IF next_state IS NULL THEN
      INSERT INTO dead VALUES (m.part, m.off, m.key, m.body, (b->>'type') || ' is not possible from state ' || now_state) ON CONFLICT DO NOTHING;
      CONTINUE;
    END IF;

    INSERT INTO inbox VALUES (b->>'event', m.part, m.off);
    INSERT INTO orders VALUES (b->>'order', next_state, coalesce((b->>'amount')::numeric, 0))
      ON CONFLICT (id) DO UPDATE SET state = excluded.state;
    IF b->>'type' = 'paid' THEN
      INSERT INTO payments VALUES (m.part, m.off, b->>'order', (b->>'amount')::numeric);
    END IF;
  END LOOP;
END $$;
COMMIT;
