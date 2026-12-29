-- Customer C3 asks to be forgotten. The log keeps the fact that documents were deleted, not what they said.
BEGIN;
CREATE TEMP TABLE gone AS SELECT id FROM documents WHERE customer = 'C3';
DELETE FROM customers WHERE id = 'C3';
COMMIT;
