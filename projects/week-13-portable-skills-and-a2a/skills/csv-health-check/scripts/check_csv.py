"""Check a CSV on standard input and print the problems as JSON. Lines count from 1."""

import argparse
import csv
import json
import sys
from collections import defaultdict


def is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


def check(rows: list[tuple[int, list[str]]], key: str) -> dict[str, object]:
    (_, header), *data = rows
    uneven = [line for line, row in data if len(row) != len(header)]
    whole = [(line, row) for line, row in data if len(row) == len(header)]
    seen: dict[str, list[int]] = defaultdict(list)
    missing: dict[str, list[int]] = {}
    mixed: dict[str, list[int]] = {}
    for index, name in enumerate(header):
        cells = [(line, row[index].strip()) for line, row in whole]
        if empty := [line for line, cell in cells if not cell]:
            missing[name] = empty
        filled = [(line, cell) for line, cell in cells if cell]
        text = [line for line, cell in filled if not is_number(cell)]
        # Mostly numbers with a few words is suspicious. Mostly words is just a text column.
        if text and len(text) * 2 < len(filled):
            mixed[name] = text
        if name == key:
            for line, cell in filled:
                seen[cell].append(line)
    return {
        "rows_checked": len(data),
        "key": key,
        "uneven_rows": uneven,
        "duplicate_keys": {value: lines for value, lines in seen.items() if len(lines) > 1},
        "missing_values": missing,
        "mixed_types": mixed,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key", required=True, help="column that should be unique")
    args = parser.parse_args()
    reader = csv.reader(sys.stdin)
    rows = [(reader.line_num, row) for row in reader if row]
    if not rows or args.key not in rows[0][1]:
        print(f"no column named {args.key!r}", file=sys.stderr)
        return 2
    print(json.dumps(check(rows, args.key), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
