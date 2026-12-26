-- Run these one at a time in Athena, in the workgroup lowcode-week05. They mirror expected/totals.csv.

-- 1. Nine rows, nine different orders. More rows than orders means the job wrote something twice.
SELECT count(*) AS row_count, count(DISTINCT order_id) AS orders, round(sum(amount), 2) AS revenue
FROM lowcode_week05.orders;

-- 2. The amount must be a number. An error here means the type mapping was lost.
SELECT product, sum(quantity) AS items, round(sum(amount), 2) AS revenue
FROM lowcode_week05.orders
GROUP BY product
ORDER BY revenue DESC;

-- 3. The internal field must be gone. Look for internal_note in the list.
SHOW COLUMNS IN lowcode_week05.orders;
