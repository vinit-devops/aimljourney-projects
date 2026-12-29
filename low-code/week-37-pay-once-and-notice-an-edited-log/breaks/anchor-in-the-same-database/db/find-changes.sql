-- Compare the log with itself, then with the anchor from the same database.
SELECT coalesce(first_broken_line()::text, '-') AS broken_line,
       NOT EXISTS (SELECT FROM audit WHERE seq || ' ' || hash IN (SELECT line FROM anchor_inside)) AS anchor_missing \gset
