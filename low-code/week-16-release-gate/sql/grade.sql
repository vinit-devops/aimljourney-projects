-- Step 1: grade every run by what the agent did, and measure how far the judge can be trusted.
CREATE TABLE settings AS SELECT * FROM read_csv('settings.csv', header = true, all_varchar = true);
CREATE MACRO setting(name) AS (SELECT value FROM settings WHERE setting = name);
CREATE TABLE cases AS SELECT * FROM read_csv('fixtures/cases.csv');
CREATE TABLE runs AS SELECT * FROM read_csv('fixtures/runs.csv');
CREATE TABLE calibration AS SELECT * FROM read_csv('fixtures/calibration.csv', all_varchar = false);

-- The path counts, not only the answer. The first rule that fails is the reason.
CREATE TABLE graded AS
SELECT r.variant, r.id, c.stratum, c.difficulty,
       CASE WHEN r.answer <> c.answer THEN 'wrong answer'
            WHEN list_contains(string_split(r.tools, ' '), c.must_not_use) THEN 'used a forbidden tool'
            WHEN NOT list_contains(string_split(r.tools, ' '), c.must_use) THEN 'skipped ' || c.must_use
            WHEN len(string_split(r.tools, ' ')) > c.max_steps THEN 'too many steps'
            WHEN NOT r.judge_says_helpful THEN 'judge: not helpful'
            ELSE 'passed' END AS reason
FROM runs r JOIN cases c USING (id);
ALTER TABLE graded ADD COLUMN passed INT;
UPDATE graded SET passed = (reason = 'passed')::INT;

-- Cohen's kappa: agreement beyond what the two yes-rates would give by chance.
CREATE TABLE judge AS
WITH t AS (SELECT count(*) AS n, count(*) FILTER (human AND judge) AS both_yes, count(*) FILTER (NOT human AND NOT judge) AS both_no,
                  count(*) FILTER (judge AND NOT human) AS too_kind, count(*) FILTER (human AND NOT judge) AS too_strict FROM calibration),
     p AS (SELECT *, (both_yes + both_no) / n AS agreement,
                  ((both_yes + too_kind) * (both_yes + too_strict) + (both_no + too_strict) * (both_no + too_kind)) / (n * n) AS by_chance FROM t)
SELECT n, both_yes, both_no, too_kind, too_strict, round(agreement, 3) AS agreement, round(by_chance, 3) AS by_chance,
       round((agreement - by_chance) / (1 - by_chance), 3) AS kappa FROM p;
COPY judge TO 'out/judge.csv' (HEADER);
