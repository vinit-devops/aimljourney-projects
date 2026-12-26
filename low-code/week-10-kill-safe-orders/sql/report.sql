-- Compares what our database believes with what the outside services saw.
CREATE TABLE crash AS SELECT * FROM read_json('out/after-crash.json');
CREATE TABLE final AS SELECT * FROM read_json('out/final.json');
CREATE TABLE orders AS SELECT unnest(orders, recursive := true) FROM final;
CREATE TABLE checkpoints AS SELECT unnest(checkpoints, recursive := true) FROM final;
CREATE TABLE outbox AS SELECT unnest(outbox, recursive := true) FROM final;
CREATE TABLE charges AS SELECT unnest(charges, recursive := true) FROM final;
CREATE TABLE requests AS SELECT unnest(requests, recursive := true) FROM final;
CREATE TABLE applied AS SELECT unnest(applied, recursive := true) FROM final;

COPY (
  SELECT o.id, o.state, o.token AS times_taken,
         (SELECT string_agg(step || ' by ' || worker, ', ' ORDER BY CASE step WHEN 'reserve' THEN 1 WHEN 'charge' THEN 2 ELSE 3 END)
          FROM checkpoints c WHERE c.order_id = o.id) AS steps,
         (SELECT count(*) FROM requests r WHERE r."order" = o.id) AS charge_requests,
         (SELECT count(*) FROM charges c WHERE c."order" = o.id) AS charges
  FROM orders o ORDER BY o.id
) TO 'out/orders.csv' (HEADER);

-- Reconciliation: charges that the processor has and we do not, at two moments.
CREATE TABLE unexplained AS
SELECT 'after the second crash' AS moment, c."order" AS order_id FROM (SELECT unnest(charges, recursive := true) FROM crash) c
WHERE c."order" NOT IN (SELECT s.order_id FROM (SELECT unnest(checkpoints, recursive := true) FROM crash) s WHERE s.step = 'charge')
UNION ALL
SELECT 'at the end', c."order" FROM charges c
WHERE c."order" NOT IN (SELECT order_id FROM checkpoints WHERE step = 'charge');
COPY (FROM unexplained ORDER BY ALL) TO 'out/reconciliation.csv' (HEADER);

COPY (
  SELECT (SELECT count(*) FROM outbox) AS messages, (SELECT len(received) FROM final) AS deliveries,
         (SELECT sum(times)::INT FROM applied) AS effects
) TO 'out/messages.csv' (HEADER);

COPY (
  SELECT "check", CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END AS result FROM (VALUES
    (1, 'every order that was not cancelled is done',
        (SELECT count(*) FILTER (state = 'done') = 8 AND count(*) FILTER (state = 'cancelled') = 2 FROM orders)),
    (2, 'no order is charged twice',
        (SELECT count(*) = count(DISTINCT "order") FROM charges)),
    (3, 'a crash after the charge leads to a second request for the same charge',
        (SELECT count(*) = 2 FROM requests WHERE "order" = 'O03')),
    (4, 'the charge we lost track of is found and then explained',
        (SELECT list(moment || ' ' || order_id) = ['after the second crash O03'] FROM unexplained)),
    (5, 'a worker that lost its lease cannot save',
        (SELECT len(refused) = 1 FROM final)),
    (6, 'an early cancellation has no side effects and a late one asks for a refund',
        (SELECT count(*) = 0 FROM requests WHERE "order" = 'O06') AND (SELECT count(*) = 1 FROM outbox WHERE id = 'O07-refund')
        AND (SELECT count(*) = 0 FROM checkpoints WHERE order_id = 'O07' AND step = 'confirm')),
    (7, 'a message that is delivered twice takes effect once',
        (SELECT len(received) FROM final) = (SELECT count(*) + 1 FROM outbox) AND (SELECT max(times) = 1 FROM applied)),
    (8, 'stock matches the orders that are still valid',
        (SELECT stock[1].free::INT = 20 - 8 FROM final))
  ) AS c(n, "check", ok) ORDER BY n
) TO 'out/checks.csv' (HEADER);
