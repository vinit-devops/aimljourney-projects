-- What the shop knows. "replay" has the same tables and stays empty until the end.
\set where shop
\ir tables.sql
\set where replay
\ir tables.sql

-- Everything Kafka handed over, one row for each delivery.
CREATE TABLE deliveries (run text, part int, off bigint, key text, body text);
CREATE TABLE lag (part int, last_message bigint, last_done bigint);
CREATE TABLE till (order_id text PRIMARY KEY, paid numeric);
\copy till FROM '/lab/fixtures/till.csv' CSV HEADER
