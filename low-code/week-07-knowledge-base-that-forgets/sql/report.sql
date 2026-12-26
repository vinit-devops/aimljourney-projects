-- Reads what the gateway answered in four rounds, what it logged, and what is really in the index.
CREATE TABLE answers AS SELECT * FROM read_csv('out/answers.csv', header = false,
  columns = {'round': 'INT', 'id': 'VARCHAR', 'status': 'VARCHAR', 'shown': 'INT', 'passages': 'VARCHAR', 'scores': 'VARCHAR', 'text': 'VARCHAR'});
CREATE TABLE audit AS SELECT * FROM read_csv('out/audit.csv', header = false, null_padding = true, all_varchar = true);
CREATE TABLE source AS SELECT * FROM read_csv('out/access.csv', types = {'deleted': 'VARCHAR'});
CREATE TABLE indexed AS SELECT * FROM read_csv('out/index.csv', types = {'text': 'VARCHAR', 'groups': 'VARCHAR'});

COPY (SELECT a.round, a.id, q.session, a.status, coalesce(a.passages, '') AS passages, coalesce(l.column5, '') AS held_back
      FROM answers a JOIN read_csv('fixtures/requests.csv') q USING (id) JOIN audit l ON l.column0::INT = a.round AND l.column1 = a.id
      ORDER BY ALL) TO 'out/rounds.csv' (HEADER);
COPY (SELECT doc, version, tenant, coalesce(groups, '') AS groups, deleted, coalesce(text, '') AS text FROM indexed ORDER BY doc) TO 'out/index_after_replay.csv' (HEADER);

CREATE MACRO passages(r, q) AS (SELECT coalesce(passages, '') FROM answers WHERE round = r AND id = q);
COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'nobody sees a passage of the other company',
        (SELECT count(*) = 28 AND bool_and(CASE WHEN id IN ('r1', 'r2') THEN NOT regexp_matches(coalesce(passages, ''), 's[0-9]')
                                                WHEN id IN ('r3', 'r4', 'r5') THEN NOT regexp_matches(coalesce(passages, ''), 'n[0-9]')
                                                ELSE shown = 0 END) FROM answers)),
    (2, 'unknown and expired sessions get the same empty answer',
        (SELECT count(*) = 6 AND count(DISTINCT (status, shown, text)) = 1 FROM answers WHERE id IN ('r6', 'r7') AND round < 4)),
    (3, 'outdated passages are held back until the index catches up',
        NOT regexp_matches(passages(2, 'r1'), 'n1|n3|n6') AND (SELECT list_sort(string_split(column5, ' ')) = ['n1', 'n3', 'n6'] FROM audit WHERE column0 = '2' AND column1 = 'r1')),
    (4, 'after delivery the new version is found and the deleted passage is not',
        contains(passages(3, 'r1'), 'n1v2') AND contains(passages(3, 'r1'), 'n8v1') AND NOT regexp_matches(passages(3, 'r1'), 'n3|n6') AND contains(passages(3, 'r2'), 'n3v2')),
    (5, 'old changes that arrive again change nothing',
        (SELECT count(*) = 12 AND bool_and(i.version = s.version AND (s.deleted = 't') = i.deleted) FROM source s LEFT JOIN indexed i USING (doc))
        AND (SELECT count(*) = 0 FROM indexed WHERE deleted AND coalesce(text, '') <> '')),
    (6, 'changes in one company do not show in the answers of the other',
        (SELECT bool_and(n = 1) FROM (SELECT id, count(DISTINCT (shown, passages, scores, text)) AS n FROM answers WHERE id IN ('r3', 'r4', 'r5') AND round < 4 GROUP BY id))),
    (7, 'the log has no question and no passage text',
        (SELECT count(*) = 0 FROM read_text('out/audit.csv') log, (SELECT text FROM indexed WHERE text <> '' UNION ALL SELECT question FROM read_csv('fixtures/requests.csv')) t
         WHERE contains(log.content, t.text))),
    (8, 'without the policy service nobody gets an answer',
        (SELECT count(*) = 7 AND bool_and(status = 'unavailable' AND shown = 0) FROM answers WHERE round = 4)),
    (9, 'the outbox is empty at the end', (SELECT count(*) = 1 FROM (SELECT unnest(string_split(trim(content, chr(10)), chr(10))) FROM read_text('out/still_waiting.csv'))))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
