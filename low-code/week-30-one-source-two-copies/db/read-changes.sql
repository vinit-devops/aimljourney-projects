-- The newest change of each document. Applying it twice gives the same result.
COPY (SELECT DISTINCT ON (document) seq, document, op, tenant, customer, title, plan, array_to_json(topic) AS topic
      FROM change_log ORDER BY document, seq DESC) TO STDOUT (FORMAT csv, HEADER);
