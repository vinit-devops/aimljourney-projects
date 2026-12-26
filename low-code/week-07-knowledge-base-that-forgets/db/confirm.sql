-- Marks a change as delivered only when the index said so. Everything else stays in the outbox.
CREATE TEMP TABLE answers (seq int, status int);
\copy answers FROM '/lab/out/delivered.csv' (FORMAT csv, HEADER)
UPDATE outbox SET delivered_at = now() FROM answers WHERE outbox.seq = answers.seq AND answers.status = 200 AND delivered_at IS NULL;
