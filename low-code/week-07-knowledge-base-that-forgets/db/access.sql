-- Starts a new round of questions and prints who may read what right now, straight from the source.
INSERT INTO rounds DEFAULT VALUES;
COPY (SELECT (SELECT max(round) FROM rounds) AS round, doc, version, tenant, to_json(groups) AS groups, deleted FROM documents ORDER BY number)
  TO STDOUT (FORMAT csv, HEADER);
