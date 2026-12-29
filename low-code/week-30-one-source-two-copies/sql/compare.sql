-- Compares every copy with the source, field by field.
CREATE TABLE source AS SELECT * FROM read_csv('out/source.csv', all_varchar = true);
CREATE TABLE copies AS SELECT * FROM read_csv('out/copies.csv', all_varchar = true);
CREATE TABLE stores AS SELECT DISTINCT store FROM read_csv('fixtures/stores.csv', all_varchar = true);
CREATE TABLE differences AS
SELECT s.store, coalesce(d.id, c.id) AS id,
       CASE WHEN d.id IS NULL THEN 'should be gone' WHEN c.id IS NULL THEN 'missing'
            WHEN c.tenant IS DISTINCT FROM d.tenant THEN 'wrong tenant' WHEN c.plan IS DISTINCT FROM d.plan THEN 'wrong plan' ELSE 'old text' END AS problem
FROM stores s CROSS JOIN source d FULL JOIN copies c ON c.store = s.store AND c.id = d.id
WHERE (s.store IS NOT NULL OR c.store IS NOT NULL)
  AND (d.id IS NULL OR c.id IS NULL OR c.tenant IS DISTINCT FROM d.tenant OR c.plan IS DISTINCT FROM d.plan OR c.title IS DISTINCT FROM d.title);
UPDATE differences SET store = (SELECT any_value(store) FROM copies c WHERE c.id = differences.id) WHERE store IS NULL;
COPY (FROM differences ORDER BY store, id::INT) TO 'out/differences.csv' (HEADER);
COPY (SELECT store, count(*) AS documents, count(*) FILTER (tenant = 'acme') AS acme, count(*) FILTER (tenant = 'bolt') AS bolt, count(*) FILTER (plan = 'gold') AS gold
      FROM (SELECT 'postgres (source)' AS store, tenant, plan FROM source UNION ALL SELECT store, tenant, plan FROM copies) GROUP BY store ORDER BY store) TO 'out/copies_overview.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'both live copies hold exactly the source documents',
        (SELECT count(*) = 0 FROM differences WHERE store LIKE '%live')),
    (2, 'both rebuilt copies hold exactly the source documents',
        (SELECT count(*) = 0 FROM differences WHERE store LIKE '%rebuilt')),
    (3, 'no copy still knows the erased customer',
        (SELECT count(*) = 0 FROM copies WHERE customer = 'C3')),
    (4, 'the change log holds nothing about the erased customer',
        (SELECT count(*) = 0 FROM read_csv('out/log-about-c3.csv', all_varchar = true, header = true))),
    (5, 'rows from the old and the new application both survived the rename',
        (SELECT count(*) = 2 FROM source WHERE id IN ('25', '26') AND plan = 'gold')),
    (6, 'an old change cannot overwrite a newer one',
        (SELECT bool_and(status = 409) FROM read_csv('out/old_change.csv'))),
    (7, 'all four copies were read',
        (SELECT count(DISTINCT store) = 4 FROM copies))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
