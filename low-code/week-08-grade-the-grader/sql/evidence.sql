-- Compares people with each other, the judge with people, and the old version with the new one.
CREATE TABLE labels AS
SELECT a.*, p1.supported AS person_1, p2.supported AS person_2,
       CASE WHEN p1.supported = p2.supported THEN p1.supported ELSE t.supported END AS people,
       try_cast(g.judge AS INT) AS judge, try_cast(g.final AS INT) AS final
FROM read_csv('fixtures/answers.csv') a
JOIN read_csv('fixtures/person_1.csv') p1 USING (id) JOIN read_csv('fixtures/person_2.csv') p2 USING (id)
LEFT JOIN read_csv('fixtures/decided_by_a_third_person.csv') t USING (id)
LEFT JOIN read_csv('out/grades.csv', all_varchar = true) g USING (id);
COPY (SELECT id, kind, question, passage, answer, person_1, person_2, people, final AS grader FROM labels
      WHERE person_1 <> person_2 OR final IS DISTINCT FROM people ORDER BY id) TO 'out/disagreements.csv' (HEADER);

-- Agreement: share of equal labels, and Cohen's kappa, which removes the agreement you would expect by chance.
CREATE TABLE pairs AS
SELECT 'person 1 and person 2' AS who, person_1 AS a, person_2 AS b FROM labels
UNION ALL SELECT 'grader and people', people, final FROM labels WHERE final IS NOT NULL;
CREATE TABLE agreement AS
SELECT who, count(*) AS answers, avg((a = b)::INT) AS same, avg(a) * avg(b) + (1 - avg(a)) * (1 - avg(b)) AS by_chance,
       count(*) FILTER (a = 0) AS wrong_answers, count(*) FILTER (a = 0 AND b = 0) AS wrong_answers_found
FROM pairs GROUP BY who;
CREATE TABLE kappa AS SELECT who, coalesce((same - by_chance) / nullif(1 - by_chance, 0), 0) AS kappa FROM agreement;
COPY (SELECT who, answers, round(same, 3) AS same, round(kappa, 3) AS kappa, wrong_answers, wrong_answers_found
      FROM agreement JOIN kappa USING (who) ORDER BY who) TO 'out/agreement.csv' (HEADER);

CREATE TABLE graded AS
SELECT 'grader' AS graded_by, "case", version, kind, coalesce(final, 0) AS good FROM labels
UNION ALL SELECT 'people', "case", version, kind, people FROM labels;
COPY (SELECT graded_by, coalesce(kind, 'all') AS kind, count(*) FILTER (version = 'old') AS questions,
             sum(good) FILTER (version = 'old') AS old_supported, sum(good) FILTER (version = 'new') AS new_supported
      FROM graded GROUP BY GROUPING SETS ((graded_by, kind), (graded_by)) ORDER BY ALL) TO 'out/scores.csv' (HEADER);

-- Paired: how often is the new answer better or worse on the same question, and could that be luck?
CREATE TABLE paired AS
SELECT graded_by, count(*) FILTER (n.good > o.good) AS better, count(*) FILTER (n.good < o.good) AS worse,
       (sum(n.good - o.good) FILTER (o.kind = 'no answer'))::INT AS no_answer_change
FROM graded n JOIN graded o USING (graded_by, "case") WHERE n.version = 'new' AND o.version = 'old' GROUP BY graded_by;
CREATE MACRO chance(b, w) AS (SELECT least(1, 2 * sum(factorial((b + w)::INT) / (factorial(k::INT) * factorial((b + w - k)::INT))) / pow(2, b + w)) FROM range(0, least(b, w) + 1) r(k));
COPY (SELECT graded_by, better, worse, round(chance(better, worse), 3) AS chance_if_equal, no_answer_change FROM paired ORDER BY graded_by) TO 'out/paired.csv' (HEADER);

-- The same grades seen in three ways: blind trust in the grader, the grader after a check, and people.
CREATE MACRO kappa_of(x) AS (SELECT round(kappa, 3) FROM kappa WHERE who = x);
COPY (
  SELECT * FROM (
    SELECT 'grader alone' AS graded_by, kappa_of('person 1 and person 2') AS people_agreement, 'not checked' AS grader_agreement, better, worse, no_answer_change FROM paired WHERE graded_by = 'grader'
    UNION ALL SELECT 'grader checked against people', kappa_of('person 1 and person 2'), coalesce(kappa_of('grader and people'), 0)::VARCHAR, better, worse, no_answer_change FROM paired WHERE graded_by = 'grader'
    UNION ALL SELECT 'people', kappa_of('person 1 and person 2'), 'not checked', better, worse, no_answer_change FROM paired WHERE graded_by = 'people'
  ) ORDER BY graded_by
) TO 'out/evidence.csv' (HEADER);
