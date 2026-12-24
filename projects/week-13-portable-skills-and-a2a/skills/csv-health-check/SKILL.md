---
name: csv-health-check
description: Check a CSV file for missing values, duplicate keys, uneven rows and mixed types. Use when someone shares a CSV or spreadsheet export and asks whether the data is clean, or before importing it.
---

# Check a CSV before anyone relies on it

1. Find out which column should be unique, such as an order number. Ask if it isn't obvious.
   Without a key, duplicates can't be judged.
2. Run `python scripts/check_csv.py --key <column> < file.csv`. It reads the whole file and prints
   JSON. Do not paste the file into the conversation.
3. Report the problems in this order: uneven rows, duplicate keys, missing values, mixed types.
   Uneven rows come first because they shift every later column and cause false reports.
4. Give line numbers. The script counts the header as line 1.
5. Suggest a fix, and never change the file without being asked.

For the usual cause of each problem and a safe repair, read `references/fixes.md`.

## Done when

- The answer says how many rows were checked and names the key column.
- Every problem the script reported is mentioned, or the answer says the file is clean.
