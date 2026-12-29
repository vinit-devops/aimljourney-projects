-- Customer C3 asks to be forgotten. The log keeps the fact that documents were deleted, not what they said.
BEGIN;
CREATE TEMP TABLE gone AS SELECT id FROM documents WHERE customer = 'C3';
DELETE FROM customers WHERE id = 'C3';
UPDATE change_log SET tenant = NULL, customer = NULL, title = NULL, plan = NULL, topic = NULL
WHERE document IN (SELECT id FROM gone) AND op = 'put';
COMMIT;
