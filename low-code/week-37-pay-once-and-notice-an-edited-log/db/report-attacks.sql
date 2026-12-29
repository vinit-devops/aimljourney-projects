COPY (SELECT attack, stopped, broken_line, anchor_missing FROM attacks ORDER BY n) TO STDOUT (FORMAT csv, HEADER);
