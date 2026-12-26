-- Step 2: compare each candidate with the baseline on the same cases and decide.
CREATE TABLE pairs AS
SELECT c.variant, c.id, if(setting('compare_by') = 'stratum', c.stratum, 'everything') AS slice, c.passed - b.passed AS change
FROM graded c JOIN graded b ON b.id = c.id AND b.variant = 'baseline' WHERE c.variant <> 'baseline';

-- Paired bootstrap: draw cases again with replacement, many times, and look at the spread of the change.
-- The draws come from md5(seed, resample, position), so every computer gets the same ones.
CREATE TABLE numbered AS
SELECT *, row_number() OVER (PARTITION BY variant, slice ORDER BY id) - 1 AS position, count(*) OVER (PARTITION BY variant, slice) AS size FROM pairs;
CREATE TABLE draws AS
SELECT n.slice, r.resample, n.position AS slot,
       (md5_number_lower(concat_ws('/', setting('seed'), n.slice, r.resample, n.position)) % n.size)::INT AS pick
FROM (SELECT DISTINCT slice, position, size FROM numbered) n, (SELECT unnest(range(setting('resamples')::INT)) AS resample) r;
CREATE TABLE resampled AS
SELECT n.variant, d.slice, d.resample, avg(n.change) AS change
FROM draws d JOIN numbered n ON n.slice = d.slice AND n.position = d.pick GROUP BY ALL;

-- The interval is what remains after cutting the same share of resamples off both ends.
CREATE TABLE spread AS
SELECT variant, slice, list_sort(list(change)) AS sorted, floor(count(*) * (1 - setting('confidence')::DOUBLE) / 2)::INT AS cut
FROM resampled GROUP BY variant, slice;
CREATE TABLE slices AS
SELECT p.variant, p.slice, count(*) AS cases, count(*) FILTER (change = -1) AS lost, count(*) FILTER (change = 1) AS gained,
       round(avg(change), 3) AS change,
       (SELECT round(sorted[1 + cut], 3) FROM spread s WHERE s.variant = p.variant AND s.slice = p.slice) AS low,
       (SELECT round(sorted[len(sorted) - cut], 3) FROM spread s WHERE s.variant = p.variant AND s.slice = p.slice) AS high
FROM pairs p GROUP BY ALL;

-- worse: the whole interval is below zero. fine: even its low end is within the tolerance. Otherwise we don't know.
CREATE TABLE verdicts AS
SELECT *, CASE WHEN high < 0 THEN 'worse' WHEN low > -setting('tolerance')::DOUBLE THEN 'fine' ELSE 'inconclusive' END AS verdict FROM slices;
COPY (FROM verdicts ORDER BY variant, slice) TO 'out/slices.csv' (HEADER);

CREATE TABLE decisions AS
SELECT variant,
       CASE WHEN bool_or(verdict = 'worse') THEN 'block'
            WHEN (SELECT kappa FROM judge) < setting('minimum_kappa')::DOUBLE THEN 'hold'
            WHEN bool_or(verdict = 'inconclusive') THEN setting('when_inconclusive') ELSE 'pass' END AS decision,
       CASE WHEN bool_or(verdict = 'worse') THEN 'worse on ' || string_agg(slice, ', ' ORDER BY slice) FILTER (verdict = 'worse')
            WHEN (SELECT kappa FROM judge) < setting('minimum_kappa')::DOUBLE THEN 'the judge does not agree with people'
            WHEN bool_or(verdict = 'inconclusive') THEN 'not enough evidence on ' || string_agg(slice, ', ' ORDER BY slice) FILTER (verdict = 'inconclusive')
            ELSE 'no slice can be worse by more than the tolerance' END AS because
FROM verdicts GROUP BY variant;
COPY (FROM decisions ORDER BY variant) TO 'out/decisions.csv' (HEADER);

-- Wilson intervals: how sure are we about each pass rate on its own? They do not answer whether two rates differ.
COPY (
  WITH s AS (SELECT variant, stratum, count(*) AS n, sum(passed) AS k, avg(passed) AS p FROM graded GROUP BY ALL)
  SELECT variant, stratum, k::INT AS passed, n AS cases, round(p, 3) AS rate,
         round((p + 1.92073 / n - 1.95996 * sqrt(p * (1 - p) / n + 0.960365 / (n * n))) / (1 + 3.84146 / n), 3) AS low,
         round((p + 1.92073 / n + 1.95996 * sqrt(p * (1 - p) / n + 0.960365 / (n * n))) / (1 + 3.84146 / n), 3) AS high
  FROM s ORDER BY variant, stratum
) TO 'out/rates.csv' (HEADER);

-- The backlog: what to look at first, by reason.
COPY (
  SELECT c.variant, c.stratum, c.reason, count(*) AS cases, string_agg(c.id, ' ' ORDER BY c.id) AS ids
  FROM graded c JOIN graded b ON b.id = c.id AND b.variant = 'baseline'
  WHERE c.variant <> 'baseline' AND c.passed = 0 AND b.passed = 1 GROUP BY ALL ORDER BY cases DESC, c.variant, c.stratum, c.reason
) TO 'out/backlog.csv' (HEADER);
