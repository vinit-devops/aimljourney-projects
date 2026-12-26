-- The disaster and the drill: the database is gone, and pg_restore builds it again from the backup.
\c postgres
SELECT clock_timestamp() AS started \gset
DROP DATABASE lab WITH (FORCE);
CREATE DATABASE lab;
\! pg_restore -U lab -d lab --exit-on-error /tmp/backup.dump
\c lab
-- A new row must get a new number. This fails if the restore forgot the counters.
INSERT INTO documents (tenant, body, added_on) VALUES ('acme', 'first write after the restore', date '2026-06-15');
DELETE FROM documents WHERE body = 'first write after the restore';
\echo seconds
SELECT round(extract(epoch FROM clock_timestamp() - :'started'::timestamptz), 2) AS seconds \gset
\echo :seconds
