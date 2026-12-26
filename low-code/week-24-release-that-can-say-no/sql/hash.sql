-- One fingerprint for each table, over every value in every row.
COPY (
  SELECT 'audit_log' AS table_name, count(*) AS row_count, md5(coalesce(string_agg(a::text, '|' ORDER BY id), '')) AS hash FROM audit_log a
  UNION ALL SELECT 'documents', count(*), md5(coalesce(string_agg(d::text, '|' ORDER BY id), '')) FROM documents d
  ORDER BY 1
) TO STDOUT (FORMAT csv, HEADER);
