-- The gateway's own cost records, by team and by the server that answered.
COPY (
  SELECT k.key_alias AS team, s.api_base AS server, count(*) AS answers,
         sum(s.prompt_tokens) AS tokens_in, sum(s.completion_tokens) AS tokens_out,
         round(sum(s.spend)::numeric, 6) AS cost, round(max(k.spend)::numeric, 6) AS key_total, max(k.max_budget) AS budget
  FROM "LiteLLM_SpendLogs" s JOIN "LiteLLM_VerificationToken" k ON k.token = s.api_key
  WHERE s.status = 'success' GROUP BY 1, 2 ORDER BY 1, 2
) TO STDOUT WITH (FORMAT csv, HEADER);
