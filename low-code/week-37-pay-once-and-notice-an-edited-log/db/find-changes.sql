-- Compare the log with itself, then with the anchor.
SELECT coalesce(first_broken_line()::text, '-') AS broken_line,
       NOT EXISTS (SELECT FROM audit WHERE seq || ' ' || hash = :'anchor') AS anchor_missing \gset
