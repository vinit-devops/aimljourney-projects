-- Forecast each initiative twice: from the plan alone, and after six weeks of real use.
CREATE MACRO chance(key) AS ('0x' || left(md5(key), 8))::BIGINT / 4294967296.0; -- the same "random" number every time
CREATE TABLE initiatives AS SELECT * FROM read_csv('fixtures/initiatives.csv');
CREATE TABLE outcomes AS SELECT * FROM read_csv('fixtures/outcomes.csv');

-- 2,000 possible futures each. Adoption follows an S-curve: slow start, fast middle, then a ceiling.
CREATE TABLE futures AS
SELECT id, n, usd_per_user_week, remaining_cost_usd,
       CASE WHEN u < 0.5 THEN ceiling_low + (ceiling_base - ceiling_low) * sqrt(2 * u)
            ELSE ceiling_high - (ceiling_high - ceiling_base) * sqrt(2 * (1 - u)) END * (0.1 + 0.9 * chance(id || 'share' || n)) AS ceiling,
       0.25 + 0.35 * chance(id || 'speed' || n) AS speed,
       5 + 13 * chance(id || 'middle' || n) AS middle_week
FROM (SELECT *, chance(id || 'ceiling' || n) AS u FROM initiatives CROSS JOIN range(2000) r(n));
CREATE MACRO users(ceiling, speed, middle_week, week) AS ceiling / (1 + exp(-speed * (week - middle_week)));

-- Futures that would have looked like the six observed weeks count more. Being 20% off is normal.
CREATE TABLE weighted AS
SELECT f.id, f.n, exp(sum(-0.5 * pow(ln(users(ceiling, speed, middle_week, o.week) / o.active_users) / 0.2, 2))) AS evidence
FROM futures f JOIN outcomes o USING (id) GROUP BY ALL;

CREATE TABLE value AS
SELECT f.id, f.n, any_value(f.remaining_cost_usd) AS remaining_cost_usd,
       sum(users(ceiling, speed, middle_week, w.week) * usd_per_user_week) AS usd -- weeks 7 to 52: what is still ahead
FROM futures f CROSS JOIN range(7, 53) w(week) GROUP BY ALL;

CREATE TABLE ranked AS
SELECT v.*, k.basis, k.weight, sum(k.weight) OVER (PARTITION BY v.id, k.basis ORDER BY v.usd, v.n) / sum(k.weight) OVER (PARTITION BY v.id, k.basis) AS position
FROM value v JOIN weighted e USING (id, n) CROSS JOIN LATERAL (VALUES ('plan', 1.0), ('evidence', e.evidence)) k(basis, weight);
CREATE TABLE forecast AS
SELECT id, basis, round(min(usd) FILTER (position >= 0.1))::INT AS p10, round(min(usd) FILTER (position >= 0.5))::INT AS p50, round(min(usd) FILTER (position >= 0.9))::INT AS p90,
       round(sum(weight) FILTER (usd > remaining_cost_usd) / sum(weight), 3) AS chance_to_pay_back
FROM ranked GROUP BY ALL;
UPDATE forecast SET chance_to_pay_back = 0 WHERE chance_to_pay_back IS NULL;
COPY (FROM forecast ORDER BY id, basis DESC) TO 'out/forecast.csv' (HEADER);

-- What the review board sees, one row for each initiative.
COPY (SELECT i.id, i.name, coalesce(i.owner, '') AS owner, i.runbook, i.risk, i.control, i.spent_usd, i.remaining_cost_usd, f.p50 AS value_still_ahead, f.chance_to_pay_back
      FROM initiatives i JOIN forecast f USING (id) WHERE basis = 'evidence' ORDER BY id) TO 'out/board.csv' (HEADER);
