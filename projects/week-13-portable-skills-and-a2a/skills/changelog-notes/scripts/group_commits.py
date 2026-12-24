"""Group "<hash> <subject>" lines from standard input into Markdown release notes."""

import argparse
import re
import sys

SUBJECT = re.compile(
    r"^(?P<hash>[0-9a-f]{7,40}) (?P<type>[a-z]+)(\([^)]*\))?(?P<bang>!)?: (?P<text>.+)$"
)
HEADINGS = {"feat": "Added", "fix": "Fixed", "perf": "Faster"}
INTERNAL = {"docs", "test", "chore", "ci", "build", "style", "refactor"}
ORDER = ("Breaking changes", "Added", "Fixed", "Faster", "Internal", "Needs a person")


def group(lines: list[str]) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {name: [] for name in ORDER}
    for line in lines:
        match = SUBJECT.match(line)
        kind = match["type"] if match else ""
        if not match or (kind not in HEADINGS and kind not in INTERNAL):
            sections["Needs a person"].append(line)
            continue
        heading = "Breaking changes" if match["bang"] else HEADINGS.get(kind, "Internal")
        text = match["text"][0].upper() + match["text"][1:]
        sections[heading].append(f"{text} ({match['hash'][:7]})")
    return sections


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    lines = [line.strip() for line in sys.stdin if line.strip()]
    if not lines:
        print("no commits on standard input", file=sys.stderr)
        return 2
    print(f"## {args.version}")
    for heading, items in group(lines).items():
        if items:
            print(f"\n### {heading}\n")
            print("\n".join(f"- {item}" for item in items))
    return 0


if __name__ == "__main__":
    sys.exit(main())
