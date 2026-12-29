CREATE TABLE changes (id text PRIMARY KEY, kind text, amount numeric, payer text, payee text, requested_by text, approved_by text, note text,
  allowed boolean NOT NULL DEFAULT false, reasons text NOT NULL DEFAULT 'no answer from the policy service');
\copy changes (id, kind, amount, payer, payee, requested_by, approved_by, note) FROM '/lab/fixtures/changes.csv' CSV HEADER

-- Ask OPA about one change at a time. Without an answer a change stays refused.
\pset tuples_only
\pset format unaligned
SELECT format($ask$\setenv BODY %L
\set answer `wget -qO- -T 5 --header 'Content-Type: application/json' --post-data "$BODY" http://opa:8181/v1/data/changes/decision`
UPDATE changes SET allowed = (a->'result'->>'allowed')::boolean, reasons = a->'result'->>'reasons'
FROM (SELECT nullif(:'answer', '')::jsonb AS a) x WHERE id = %L AND a ? 'result';
$ask$, json_build_object('input', json_build_object('kind', kind, 'amount', amount, 'requested_by', requested_by, 'approved_by', string_to_array(approved_by, ' '))), id)
FROM changes ORDER BY id
\g /tmp/ask.sql
\i /tmp/ask.sql
