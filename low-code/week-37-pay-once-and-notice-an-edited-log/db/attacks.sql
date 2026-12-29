-- Each attack runs in its own transaction and is undone afterwards. Only what we noticed is kept.
CREATE TABLE attacks (n int, attack text, stopped text, broken_line text, anchor_missing boolean);
\set anchor `cat /lab/out/anchor.txt`

\ir find-changes.sql
INSERT INTO attacks VALUES (0, 'none', 'no', :'broken_line', :'anchor_missing');

-- 1. The application's own role tries to change a line.
\set ON_ERROR_STOP off
SET ROLE app;
UPDATE audit SET detail = 'nothing happened' WHERE seq = 5 \g /dev/null
\set refused :ERROR
RESET ROLE;
\set ON_ERROR_STOP on
\ir find-changes.sql
INSERT INTO attacks VALUES (1, 'the application edits a line', CASE WHEN :'refused' = 'true' THEN 'by the database' ELSE 'no' END, :'broken_line', :'anchor_missing');

-- 2. The database owner edits one line.
BEGIN;
UPDATE audit SET detail = 'pay-003 3.00 done' WHERE seq = 5;
\ir find-changes.sql
ROLLBACK;
INSERT INTO attacks VALUES (2, 'the owner edits a line', 'no', :'broken_line', :'anchor_missing');

-- 3. The owner edits one line and then calculates every hash again.
BEGIN;
\ir rewrite-history.sql
\ir find-changes.sql
ROLLBACK;
INSERT INTO attacks VALUES (3, 'the owner edits a line and rebuilds all hashes', 'no', :'broken_line', :'anchor_missing');

-- 4. The owner deletes the last lines.
BEGIN;
DELETE FROM audit WHERE seq > 12;
\ir find-changes.sql
ROLLBACK;
INSERT INTO attacks VALUES (4, 'the owner deletes the last lines', 'no', :'broken_line', :'anchor_missing');
