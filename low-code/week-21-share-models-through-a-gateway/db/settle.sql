-- The gateway writes costs in batches, so its totals are behind for a while.
-- Wait until all seven answers are booked and the team totals agree with them, but not for ever.
DO $$
BEGIN
  FOR attempt IN 1..50 LOOP
    EXIT WHEN (SELECT count(*) = 7 AND abs(sum(spend) - (SELECT sum(spend) FROM "LiteLLM_VerificationToken")) < 0.000001
               FROM "LiteLLM_SpendLogs" WHERE status = 'success');
    PERFORM pg_sleep(0.5);
  END LOOP;
END $$;
