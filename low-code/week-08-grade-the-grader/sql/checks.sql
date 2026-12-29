CREATE TABLE grades AS SELECT * FROM read_csv('out/grades.csv', all_varchar = true);
CREATE TABLE agreement AS SELECT * FROM read_csv('out/agreement.csv');
CREATE TABLE decisions AS SELECT * FROM read_csv('out/decisions.csv');
CREATE TABLE scores AS SELECT * FROM read_csv('out/scores.csv');
CREATE MACRO decided(x) AS (SELECT decision FROM decisions WHERE graded_by = x);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every answer has one verdict', (SELECT count(*) = 48 AND count(DISTINCT id) = 48 AND bool_and(judge IN ('0', '1')) FROM grades)),
    (2, 'two people agree well enough to be the reference', (SELECT kappa >= 0.6 FROM agreement WHERE who = 'person 1 and person 2')),
    (3, 'a third person settled every disagreement',
        (SELECT count(*) = 0 FROM read_csv('fixtures/person_1.csv') a JOIN read_csv('fixtures/person_2.csv') b USING (id)
         ANTI JOIN read_csv('fixtures/decided_by_a_third_person.csv') USING (id) WHERE a.supported <> b.supported)),
    (4, 'the judge alone would release the new version', decided('grader alone') = 'release'),
    (5, 'a check against people stops the judge', decided('grader checked against people') = 'fix the grader'),
    (6, 'people hold the new version back', decided('people') = 'hold'),
    (7, 'the simple rule agrees with people when there is no answer',
        (SELECT count(*) = 12 AND bool_and(g.rule = coalesce(t.supported, p.supported)::VARCHAR) FROM grades g JOIN read_csv('fixtures/person_1.csv') p USING (id)
         LEFT JOIN read_csv('fixtures/decided_by_a_third_person.csv') t USING (id) WHERE g.rule <> 'not used'))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
