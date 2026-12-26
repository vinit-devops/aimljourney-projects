-- Part 1: what each scaling signal did to users and to the bill.
CREATE TABLE settings AS FROM read_json('settings.json');
CREATE TABLE minutes AS FROM read_csv('out/minutes.csv');
CREATE TABLE signals AS
SELECT signal, sum(arriving)::INT AS arrived, sum(served)::INT AS served, sum(refused)::INT AS refused, arg_max(waiting, minute)::INT AS waiting_at_end,
       round(max(waiting / (ready_replicas * (SELECT requests_per_replica_minute FROM settings))), 1) AS longest_wait_min,
       round(sum(paid_replicas) / 60, 1) AS gpu_hours, max(paid_replicas)::INT AS most_replicas,
       round(1000 * gpu_hours * (SELECT gpu_usd_per_hour FROM settings) / sum(minutes.served), 2) AS usd_per_1000_served
FROM minutes GROUP BY signal;
COPY (FROM signals ORDER BY refused, signal) TO 'out/signals.csv' (HEADER);
COPY (PIVOT (SELECT minute, signal, ready_replicas FROM minutes WHERE minute % 10 = 0) ON signal USING any_value(ready_replicas) ORDER BY minute) TO 'out/replicas.csv' (HEADER);

-- Part 2: hosting or buying? Hosting pays for whole replicas around the clock, plus the people who run them.
-- average_use is the share of the time a replica is busy. It is far below 1 because demand has peaks and nights.
CREATE TABLE volumes AS
SELECT v AS requests_per_month, greatest(s.min_replicas, ceil(v / (s.requests_per_replica_minute * 60 * 730 * s.average_use)))::INT AS replicas,
       round(replicas * 730 * s.gpu_usd_per_hour + s.engineer_usd_per_month)::INT AS hosted_usd,
       round(v / 1000 * s.managed_usd_per_1000_requests)::INT AS managed_usd,
       CASE WHEN hosted_usd <= managed_usd THEN 'host' ELSE 'buy' END AS cheaper
FROM settings s, (SELECT unnest([250000, 500000, 1000000, 2000000, 3000000, 5000000, 10000000]) AS v);
COPY (FROM volumes ORDER BY requests_per_month) TO 'out/volumes.csv' (HEADER);

-- The exact point: the smallest volume, in steps of 10,000, from which hosting is never more expensive again.
CREATE TABLE break_even AS
WITH steps AS (
  SELECT v, greatest(s.min_replicas, ceil(v / (s.requests_per_replica_minute * 60 * 730 * s.average_use))) * 730 * s.gpu_usd_per_hour + s.engineer_usd_per_month AS hosted,
         v / 1000 * s.managed_usd_per_1000_requests AS managed
  FROM settings s, (SELECT unnest(range(10000, 20000000, 10000)) AS v)
) SELECT max(v) + 10000 AS break_even FROM steps WHERE hosted > managed;
COPY (FROM break_even) TO 'out/break_even.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every arriving request is served or refused or still waiting',
        (SELECT bool_and(arrived = served + refused + waiting_at_end) FROM signals)),
    (2, 'gpu use never reports more than 100 percent although demand is higher',
        (SELECT max(gpu_use_pct) = 100 AND max(arriving) FILTER (gpu_use_pct = 100) > 60 * min(ready_replicas) FROM minutes)),
    (3, 'scaling on arrivals and the queue refuses the fewest requests',
        (SELECT arg_min(signal, refused) = 'waiting and arriving' FROM signals)),
    (4, 'scaling on gpu use reaches nine replicas at least ten minutes later',
        (SELECT min(minute) FILTER (signal = 'gpu use') >= 10 + min(minute) FILTER (signal = 'waiting and arriving') FROM minutes WHERE ready_replicas >= 9)),
    (5, 'hosting costs more than the managed price at low volume and less at high volume',
        (SELECT arg_min(hosted_usd > managed_usd, requests_per_month) AND NOT arg_max(hosted_usd > managed_usd, requests_per_month) FROM volumes)),
    (6, 'the break-even point lies between the two volumes where the cheaper choice changes',
        (SELECT break_even > (SELECT max(requests_per_month) FROM volumes WHERE hosted_usd > managed_usd) AND break_even <= (SELECT min(requests_per_month) FROM volumes WHERE hosted_usd <= managed_usd) FROM break_even))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
