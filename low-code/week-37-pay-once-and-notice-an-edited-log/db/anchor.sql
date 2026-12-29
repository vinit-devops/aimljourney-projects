-- How many lines the log has now, and the hash of the last one.
\pset tuples_only
\pset format unaligned
SELECT seq || ' ' || hash FROM audit ORDER BY seq DESC LIMIT 1;
