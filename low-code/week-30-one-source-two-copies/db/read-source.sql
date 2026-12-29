COPY (SELECT id, tenant, customer, title, plan FROM documents ORDER BY id) TO STDOUT (FORMAT csv, HEADER);
