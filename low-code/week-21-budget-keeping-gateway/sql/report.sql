-- Reads the client's log and the gateway's ledger, and checks one against the other. Money is in millionths of a dollar.
CREATE TABLE replies AS FROM read_csv('out/replies.csv');
CREATE TABLE ledger AS FROM read_json('out/ledger.json');
CREATE TABLE limits AS
SELECT key AS tenant, (value->>'budget')::INT AS budget FROM (SELECT unnest(map_entries(tenants::JSON::MAP(VARCHAR, JSON)), recursive := true) FROM read_json('gateway.json'));
CREATE TABLE tenants AS
SELECT l.tenant, l.budget, coalesce(sum(g.charged), 0)::INT AS total, count(g.id) AS paid_requests,
       count(*) FILTER (g.state = 'lost') AS lost, coalesce(sum(g.reserved - g.charged), 0)::INT AS given_back
FROM limits l LEFT JOIN ledger g USING (tenant) GROUP BY ALL;
COPY (FROM tenants ORDER BY tenant) TO 'out/tenants.csv' (HEADER);
COPY (SELECT id, step, tenant, status, coalesce(tried, '') AS tried, charged, note FROM replies ORDER BY id, time_ms) TO 'out/requests.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'no tenant is ever charged more than its budget',
        (SELECT bool_and(total <= budget) FROM tenants)),
    (2, 'a burst from one tenant is limited and its neighbour is not',
        (SELECT count(*) FILTER (step = 'burst' AND status = 429) = 3 AND count(*) FILTER (step = 'during burst' AND status = 200) = 1 FROM replies)),
    (3, 'an outage of the primary is hidden by the fallback',
        (SELECT count(*) = 3 AND bool_and(status = 200 AND tried = 'primary fallback') FROM replies WHERE step = 'outage')),
    (4, 'after three failures the breaker stops calling the primary and later tries it again',
        (SELECT bool_and(tried = 'fallback') FILTER (step = 'breaker open') AND bool_and(tried = 'primary') FILTER (step IN ('breaker trial', 'breaker closed')) FROM replies)),
    (5, 'a repeated request gets the same answer and is charged once',
        (SELECT count(DISTINCT answer) = 1 AND count(*) FILTER (charged > 0) = 1 FROM replies WHERE id IN ('R01', 'R07') OR step = 'old duplicate')),
    (6, 'a cached answer never reaches another tenant',
        (SELECT (SELECT note FROM replies WHERE step = 'cache') = 'cache' AND (SELECT note FROM replies WHERE step = 'cache other tenant') = 'primary')),
    (7, 'the request lost in the crash stays charged at its full reservation',
        (SELECT count(*) = 1 AND bool_and(charged = reserved) FROM ledger WHERE state = 'lost')),
    (8, 'no reservation is left open',
        (SELECT count(*) = 0 FROM ledger WHERE state = 'reserved'))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
