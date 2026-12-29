COPY (SELECT id, amount, requested_by, approved_by, allowed, reasons FROM changes ORDER BY id) TO STDOUT (FORMAT csv, HEADER);
