-- Every row of the log that still holds personal data of the erased customer.
COPY (SELECT seq, document, op, customer, title FROM change_log WHERE customer = 'C3' ORDER BY seq) TO STDOUT (FORMAT csv, HEADER);
