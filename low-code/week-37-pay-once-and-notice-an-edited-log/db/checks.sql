\set anchor `cat /lab/out/anchor.txt`
\set differences `tail -n +2 /lab/out/bank_differences.csv`
COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'a repeated payment request moves money once',
        (SELECT count(*) = 1 FROM transfers WHERE idempotency_key = 'pay-002') AND (SELECT answer = 'already done' FROM attempts WHERE attempt = 3)),
    (2, 'a key cannot be used again for another amount', (SELECT answer LIKE 'refused%' FROM attempts WHERE attempt = 5)),
    (3, 'no transfer creates or loses money', (SELECT sum(amount) = 0 FROM entries)),
    (4, 'nobody spends money they do not have',
        (SELECT answer LIKE 'refused%' FROM attempts WHERE attempt = 6) AND (SELECT min(s) >= 0 FROM (SELECT sum(amount) AS s FROM entries WHERE account <> 'opening' GROUP BY account) x)),
    (5, 'the bank statement shows exactly one payment we do not know', :'differences' = 'pay-007,15.00,'),
    (6, 'only changes approved by enough other people move money',
        (SELECT array_agg(replace(idempotency_key, 'change-', '') ORDER BY 1) = ARRAY['C1', 'C4'] FROM transfers WHERE idempotency_key LIKE 'change-%')),
    (7, 'every payment attempt and every change is in the log',
        (SELECT count(*) FROM audit) = (SELECT count(*) FROM attempts) + (SELECT count(*) FROM changes)),
    (8, 'an untouched log raises no alarm', (SELECT broken_line = '-' AND NOT anchor_missing FROM attacks WHERE n = 0)),
    (9, 'the application cannot change the log', (SELECT stopped = 'by the database' FROM attacks WHERE n = 1)),
    (10, 'an edited line breaks the chain where it was edited', (SELECT broken_line = '5' FROM attacks WHERE n = 2)),
    (11, 'a log with all hashes rebuilt or lines missing is noticed', (SELECT bool_and(broken_line <> '-' OR anchor_missing) FROM attacks WHERE n IN (3, 4)))
  ) AS c(n, "check", ok) ORDER BY n
) TO STDOUT (FORMAT csv, HEADER);
