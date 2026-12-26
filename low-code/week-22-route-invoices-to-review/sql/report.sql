-- Grades the decisions against values that a person typed in from the originals.
CREATE TABLE graded AS
SELECT d.invoice, t.kind, d.route, d.decision, coalesce(d.reasons, '') AS reasons, d.number, d.total,
       coalesce(d.number = t.number, false) AS number_right, coalesce(d.total::DECIMAL(10, 2) = t.total::DECIMAL(10, 2), false) AS total_right
FROM read_csv('out/decisions.csv') d JOIN read_csv('fixtures/truth.csv') t USING (invoice);
COPY (FROM graded ORDER BY invoice) TO 'out/invoices.csv' (HEADER);
COPY (SELECT route, count(*) AS invoices, count(*) FILTER (decision = 'accept') AS accepted, count(*) FILTER (decision = 'person') AS to_a_person,
             count(*) FILTER (decision = 'accept' AND NOT (number_right AND total_right)) AS accepted_with_a_mistake
      FROM graded GROUP BY route ORDER BY route) TO 'out/routes.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every invoice gets exactly one decision',
        (SELECT count(*) = 18 AND count(DISTINCT invoice) = 18 FROM graded)),
    (2, 'every value has a position on the page',
        (SELECT count(*) > 60 AND bool_and(x IS NOT NULL AND y IS NOT NULL) FROM read_csv('out/found.csv'))),
    (3, 'no accepted invoice has a wrong total',
        (SELECT count(*) = 0 FROM graded WHERE decision = 'accept' AND NOT total_right)),
    (4, 'everything sent to a person comes with a reason',
        (SELECT count(*) > 0 AND bool_and(reasons <> '') FROM graded WHERE decision = 'person')),
    (5, 'digital invoices are never read as images',
        (SELECT bool_and(route = 'text') FROM graded WHERE kind = 'digital')),
    (6, 'at least 70 percent of the invoices need no person',
        (SELECT avg((decision = 'accept')::INT) >= 0.7 FROM graded)),
    (7, 'the report shows the wrong invoice number that arithmetic cannot see',
        (SELECT string_agg(invoice, ' ') = 'I17' FROM graded WHERE decision = 'accept' AND NOT number_right))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
