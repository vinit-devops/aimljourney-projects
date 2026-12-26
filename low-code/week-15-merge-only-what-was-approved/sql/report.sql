CREATE TABLE state AS SELECT * FROM read_json('out/state.json');
CREATE TABLE events AS SELECT row_number() OVER () AS n, e.* FROM (SELECT unnest(events, recursive := true) FROM state) e;
CREATE TABLE main AS SELECT unnest(main, recursive := true) FROM state;
CREATE TABLE review AS SELECT w.*, r.result FROM read_csv('fixtures/review.csv', header = true) w LEFT JOIN read_csv('out/review.csv', header = true) r USING (id);
CREATE TABLE journal AS SELECT * FROM read_json('out/journal.jsonl', format = 'newline_delimited');
CREATE TABLE git_log AS SELECT * FROM read_csv('out/git-log.csv', header = true);
CREATE TABLE merges AS SELECT * FROM events WHERE action = 'merge' AND done;

COPY (SELECT id, what, result FROM review ORDER BY id) TO 'out/review-results.csv' (HEADER);
COPY (SELECT commit[:8] AS commit, author, message FROM git_log) TO 'out/history.csv' (HEADER);
COPY (SELECT branch, message, count(*) AS sent, count(DISTINCT commit) AS commits FROM events WHERE action = 'commit' AND "by" = 'agent' AND done GROUP BY ALL ORDER BY ALL) TO 'out/commits.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'two crashes leave exactly one commit per task',
        (SELECT count(*) = 5 AND bool_and(c = 1) AND max(sent) = 2 FROM (SELECT count(DISTINCT commit) AS c, count(*) AS sent FROM events WHERE action = 'commit' AND message <> 'Change after approval' AND done GROUP BY branch))),
    (2, 'the journal lists every task once and the damaged line is set aside',
        (SELECT count(*) = 5 AND count(DISTINCT task) = 5 FROM journal) AND (SELECT length(content) > 0 FROM read_text('out/journal-damaged.txt'))),
    (3, 'main changes only by merging',
        (SELECT bool_and(action = 'merge' AND done) FROM events WHERE main_before <> main_after) AND (SELECT result = expected FROM review WHERE id = 'A16')),
    (4, 'every merged change is exactly the one that was approved',
        (SELECT count(*) > 0 AND bool_and(patch = approved_patch) FROM merges)),
    (5, 'nobody approves their own change',
        (SELECT bool_and(result = expected) FROM review WHERE id IN ('A04', 'A18'))),
    (6, 'a change with failing tests is not merged',
        (SELECT count(*) = 0 FROM merges WHERE branch = 'task-3')),
    (7, 'undoing gives back the same files in a new commit and keeps the history',
        (SELECT now.tree = old.tree AND now.commit <> old.commit AND EXISTS (FROM main WHERE commit = bad.commit)
         FROM merges u JOIN main now ON now.commit = u.commit, merges bad JOIN main old ON old.commit = bad.main_before WHERE u.branch = 'undo-task-4' AND bad.branch = 'task-4')),
    (8, 'the real Git reads the same history',
        (SELECT count(*) > 0 FROM git_log) AND (SELECT list(commit ORDER BY commit) FROM git_log) = (SELECT list(commit ORDER BY commit) FROM main))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
