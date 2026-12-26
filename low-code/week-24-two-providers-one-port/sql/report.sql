-- Puts both providers side by side and compares what the port returned.
CREATE TABLE outcomes AS FROM read_json('out/outcomes.jsonl');
CREATE TABLE capabilities AS
SELECT feature, unnest(['alpha', 'beta']) AS provider, unnest([how->>'alpha', how->>'beta']) AS how
FROM (SELECT unnest(json_keys(j->'capabilities')) AS feature, j->'capabilities'->feature AS how FROM (SELECT content::JSON AS j FROM read_text('mapping.json')));
CREATE TABLE matrix AS
SELECT a.case_id, a.needs, a.text AS text_alpha, b.text AS text_beta, a.tools AS tools_alpha, b.tools AS tools_beta, a.finish AS finish_alpha, b.finish AS finish_beta,
       a.tokens AS tokens_alpha, b.tokens AS tokens_beta, a.error AS error_alpha, b.error AS error_beta, a.retry AS retry_alpha, b.retry AS retry_beta,
       a.text = b.text AND a.tools = b.tools AND a.finish = b.finish AND a.error = b.error AND a.retry = b.retry AS same,
       CASE WHEN 'refuse' IN (coalesce(ca.how, 'exact'), coalesce(cb.how, 'exact')) THEN 'one refuses' WHEN 'lossy' IN (coalesce(ca.how, 'exact'), coalesce(cb.how, 'exact')) THEN 'one is lossy' ELSE 'exact on both' END AS how
FROM (FROM outcomes WHERE provider = 'alpha') a JOIN (FROM outcomes WHERE provider = 'beta') b USING (case_id)
LEFT JOIN capabilities ca ON ca.feature = a.needs AND ca.provider = 'alpha' LEFT JOIN capabilities cb ON cb.feature = a.needs AND cb.provider = 'beta';
COPY (SELECT case_id, needs, how, same, finish_alpha, finish_beta, tokens_alpha, tokens_beta FROM matrix ORDER BY case_id) TO 'out/matrix.csv' (HEADER);
COPY (SELECT case_id, provider, called, text, tools, finish, notes, error, retry FROM outcomes ORDER BY case_id, provider) TO 'out/outcomes.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every case has one outcome for each provider',
        (SELECT count(*) = 22 AND count(DISTINCT (case_id, provider)) = 22 FROM outcomes)),
    (2, 'exact features give the same result from both providers',
        (SELECT count(*) = 5 AND bool_and(same) FROM matrix WHERE how = 'exact on both' AND error_alpha = '')),
    (3, 'every lossy translation leaves a note',
        (SELECT bool_and(notes <> '') AND count(*) = 2 FROM outcomes WHERE called AND EXISTS (FROM capabilities c WHERE c.provider = outcomes.provider AND c.how = 'lossy' AND contains(outcomes.needs, c.feature)))),
    (4, 'what a provider cannot do is refused before it is called',
        (SELECT count(*) = 1 AND bool_and(NOT called AND error LIKE 'not possible here%') FROM outcomes WHERE needs = 'image input' AND provider = 'alpha')),
    (5, 'errors from both providers lead to the same decision about a retry',
        (SELECT count(*) = 3 AND bool_and(error_alpha = error_beta AND retry_alpha = retry_beta) FROM matrix WHERE case_id IN ('P09', 'P10', 'P11'))),
    (6, 'every finish reason is translated',
        (SELECT count(*) > 0 AND bool_and(finish <> 'unknown') FROM outcomes WHERE called AND error = '')),
    (7, 'token counts differ although the text is the same',
        (SELECT count(*) = 3 AND bool_and(tokens_alpha <> tokens_beta) FROM matrix WHERE case_id IN ('P01', 'P02', 'P03')))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
