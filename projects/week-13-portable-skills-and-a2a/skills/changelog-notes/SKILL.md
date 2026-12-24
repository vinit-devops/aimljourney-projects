---
name: changelog-notes
description: Turn a list of git commits into grouped release notes and flag breaking changes. Use when someone asks for release notes, a changelog, or a summary of what changed between two versions.
---

# Write release notes from commits

1. Get the commits, one per line, as `<hash> <subject>`. For a git repository that is
   `git log --format="%h %s" v1.4.0..v1.5.0`.
2. Pipe them into the script: `python scripts/group_commits.py --version 1.5.0`.
3. Rewrite each line for a reader who has never seen the code. Say what they can do now, or what
   no longer goes wrong. Keep the hash at the end of the line.
4. Put breaking changes first and say what the reader has to do about each one. If the commit does
   not say, ask the author. Never guess a migration step.
5. The script lists commits it could not place under "Needs a person". Sort them yourself and
   leave none out without saying so.

If you are unsure how a commit type maps to a heading, or a commit reverts another, read
`references/commit-types.md`.

## Done when

- Every commit from step 1 is in the notes or listed as left out, with a reason.
- No line contains a ticket number or internal name without an explanation.
