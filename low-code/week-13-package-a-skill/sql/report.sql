CREATE TABLE skills AS SELECT * FROM read_csv('out/skills.csv', header = true);
CREATE TABLE selection AS SELECT * FROM read_csv('out/selection.csv', header = true);
CREATE TABLE direct AS SELECT * FROM read_csv('out/direct.csv', header = true, all_varchar = true);
CREATE TABLE messages AS SELECT * FROM read_csv('out/messages.csv', header = true, all_varchar = true);
CREATE TABLE shapes AS SELECT * FROM read_csv('fixtures/shapes.csv', header = true, all_varchar = true);

CREATE TABLE misses AS SELECT id, right_skill, picked, shared_words FROM selection WHERE picked <> right_skill;
COPY (FROM misses ORDER BY id) TO 'out/misses.csv' (HEADER);
CREATE TABLE cost AS
SELECT (SELECT sum(start + body + "references") FROM skills)::INT AS everything_loaded, (SELECT sum(start) FROM skills)::INT AS names_and_descriptions,
       round(avg(tokens))::INT AS loaded_on_demand, max(tokens) AS most_loaded FROM selection;
COPY cost TO 'out/tokens.csv' (HEADER);

-- The final answer that each way of asking gave.
CREATE TABLE answers AS
SELECT d.id, d.reason AS direct, d.missing,
       (SELECT coalesce(m.reply->>'$.result.structuredContent.reason', m.reply->>'$.result.content[0].text') FROM messages m WHERE m.message = 'mcp call' AND m.id = d.id) AS mcp,
       (SELECT coalesce(m.reply->>'$.result.task.artifacts[0].parts[0].data.reason', m.reply->>'$.error.message', m.reply->>'$.result.task.status.message.parts[0].text')
        FROM messages m WHERE m.message LIKE 'a2a %' AND m.id = d.id ORDER BY m.message DESC LIMIT 1) AS a2a
FROM direct d;
COPY (SELECT id, direct, mcp, a2a FROM answers ORDER BY id) TO 'out/answers.csv' (HEADER);

CREATE TABLE shape_results AS
SELECT s.message, s.part, s.path, s.expected, count(*) AS messages,
       count(*) FILTER (CASE WHEN s.expected = 'present' THEN json_exists(CASE s.part WHEN 'request' THEN m.request ELSE m.reply END, s.path)
                             ELSE coalesce(json_extract_string(CASE s.part WHEN 'request' THEN m.request ELSE m.reply END, s.path) = s.expected, false) END) AS correct
FROM shapes s JOIN messages m USING (message) GROUP BY ALL;
COPY (FROM shape_results ORDER BY message, part DESC, path) TO 'out/shapes.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every skill folder follows the format',
        (SELECT count(*) = 4 AND bool_and(coalesce(problem, '') = '') FROM skills)),
    (2, 'at least 22 of 24 requests get the right skill',
        (SELECT count(*) FROM misses) <= 2),
    (3, 'requests that no skill covers load no skill',
        (SELECT bool_and(picked = 'none') FROM selection WHERE right_skill = 'none')),
    (4, 'loading on demand needs less than half of loading everything',
        (SELECT loaded_on_demand * 2 < everything_loaded FROM cost)),
    (5, 'complete questions get the same answer directly and over MCP and over A2A',
        (SELECT count(*) = 6 AND bool_and(direct = mcp AND direct = a2a) FROM answers WHERE coalesce(missing, '') = '')),
    (6, 'a missing value is asked for and answered in the same task',
        (SELECT count(*) = 2 AND bool_and(direct = a2a AND mcp = 'missing: receipt') FROM answers WHERE coalesce(missing, '') <> '')),
    (7, 'every message has the fields that its protocol requires',
        (SELECT count(*) = 18 AND bool_and(correct = messages) FROM shape_results))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
