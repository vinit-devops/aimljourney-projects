-- A real backup with pg_dump, then seven more writes that the backup cannot contain.
\! pg_dump -U lab -d lab -Fc --exclude-table-data=audit_log -f /tmp/backup.dump
INSERT INTO documents (tenant, body, added_on) SELECT 'acme', 'written after the backup ' || n, date '2026-06-14' FROM generate_series(1, 7) n;
