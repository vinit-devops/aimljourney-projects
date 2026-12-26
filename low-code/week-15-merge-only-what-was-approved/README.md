# Merge only what was approved, even after a crash

**Week 15: Coding agent SDLC and long-running tasks**

## The problem

A coding agent works through five tasks overnight. Twice, its process dies. The first time it had just saved a commit but not noted it. The second time it was halfway through writing the note. In the morning nobody wants to find work done twice, or not at all.

Then people review. The lead approves a change, and the agent "improves" it a minute later. The tests still pass. If the approval still counts, code that nobody has read is now in production.

A good result is a job that continues where it can prove it stopped, and a main branch that accepts exactly what was approved.

## What you will learn

- Use a journal to continue a long job, and recognise a damaged line in it.
- Make a repeated step harmless, because after a crash you can't know whether it happened.
- Tie an approval to the content of a change instead of the name of a branch.
- Build a review flow in n8n that asks, while the code host decides.
- Take back a change with a new commit instead of rewriting history.

## Architecture

```mermaid
flowchart LR
  A[Scripted agent] -- commit --> H[Code host]
  A <--> J[(Journal)]
  R[Review steps<br/>in n8n] -- approve, update,<br/>merge, undo --> H
  H --> G{Approved change?<br/>Newest main?<br/>Tests pass?}
  G -- all yes --> M[New commit on main]
  G -- any no --> X[Refused, with reason]
  M --> L[Git reads<br/>the history] --> S[Checks in SQL]
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Approve the change itself | Approve the exact commit | You also want a new review whenever main has moved. It is stricter and slower. |
| A journal the agent writes | A workflow engine with durable steps | Jobs are long, many run at once, or several programs take part |
| Undo with a new commit | Reset main to an older commit | Never on a shared branch. Others have already built on it. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [n8n](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.git/) | 3.7.6 | Sustainable Use License (source available, free for internal use) | The review flow |
| [Git](https://git-scm.com/docs/git-revert) | 2.56.1, inside the n8n image | GPL-2.0 | Reading the finished repository |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Checks |

## Set up

You need Docker with Compose v2 and about 1 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-15             # shows what would be downloaded, and how large it is
sh low-code/lab.sh setup week-15 --download
```

The lab makes its own small repository in a scratch folder. It never touches yours.

## Run it

```sh
sh low-code/lab.sh check week-15
```

The message "killed by SIGKILL" appears twice. Those are the two planned crashes.

- `expected/commits.csv`: tasks 2 and 4 were sent twice, and each has one commit.
- `expected/review-results.csv`: twenty review steps and the reason for each refusal.
- `expected/history.csv`: main as Git shows it. Tasks 1 and 4 were merged, and task 4 was undone.

Open the flow with `sh low-code/lab.sh open week-15`, go to <http://localhost:5678> and create the local owner account with a made-up email. To keep an edited workflow, use **Download** in the n8n menu and save it over the file in `workflow/`.

| File | What it is |
| --- | --- |
| `fixtures/review.csv` | The review, one step per line |
| `workflow/review.json` | Sends each step to the code host |
| `settings.json` | Three rules of the code host that you can weaken |
| `worker.mjs` | The agent's job with its journal |

## Experiments

Use `sh low-code/lab.sh run week-15` after each change and read `out/review-results.csv` and `out/history.csv` in `low-code/.lab/week-15-merge-only-what-was-approved/`.

### 1. Approve without reading

After line A08 in `fixtures/review.csv`, add two lines: B1, in which the lead approves `task-2` again, and B2, which merges it.

**Done when:** the changed code is on main, all checks pass, and you can say what the agent slipped in by reading `new_code` in line A06. Then name one thing the review step could show the lead so that this is noticed.

### 2. Let the flow help

Step A10 is refused because the branch is behind main. In n8n, add an If node after **Merge into main** that looks for "behind main" in the answer. On yes, call `update` and then `merge` again. On no, go to **Result** as before.

**Done when:** A10 no longer stops at "behind main" but reports that the tests fail, and you can explain why the flow may do this by itself without weakening any rule.

### 3. Change the code and keep the approval

In line A06, replace the new code with the text that the agent wrote first. You find it in `agent/tasks.json` under T2. Put quotation marks around it, because it contains commas.

**Done when:** A08 is merged with the old approval, and you can explain why that is correct although the agent wrote to the branch after the approval.

### 4. Undo at the wrong moment

Before line A17, add three lines that approve, update and merge `task-5`. Leave the undo as it is.

**Done when:** you can see in the history which change was really undone, know which check noticed it, and have a rule for what an undo step must name.

## Failure modes

```sh
sh low-code/lab.sh break week-15 approval-covers-the-branch
sh low-code/lab.sh break week-15 tests-are-optional
sh low-code/lab.sh break week-15 repeated-commits-count-twice
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `approval-covers-the-branch` | The agent's late change is merged with the old approval, and its tests pass | The merged change is compared with the approved one |
| `tests-are-optional` | Task 3 reaches main although its test fails | The check on task 3 |
| `repeated-commits-count-twice` | After the crashes, tasks 2 and 4 have two commits with the same content | Commits are counted per task |

## Verify your work

- `sh low-code/lab.sh check week-15` ends with "all checks passed".
- You can explain why the agent in task 2 may send its commit again, and what would go wrong if sending meant paying an invoice.
- If you have Git, run `git --git-dir=low-code/.lab/week-15-merge-only-what-was-approved/out/repo/.git log --graph --oneline main` and find the undo.

## What is real and what is simulated

**Real:** the crashes, the journal, the test runs before a merge, and the repository. The code host writes Git's own file format, and Git reads the finished history in the lab.

**Simulated:** the agent, which is a script with planned mistakes, and the people. The code host is a small supplied server. GitHub and GitLab have similar rules, but this lab doesn't test them, and their settings and defaults differ. Commit dates are counted instead of read from a clock, so that every run gives the same history.

The code host trusts the name in each request. A real one checks who is signed in. It also keeps approvals in memory, so they would be lost if it stopped.

The undo here takes back only the newest merge. `git revert` can take back older ones, and may then need a person to solve conflicts.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. All data is made up.

```sh
sh low-code/lab.sh stop week-15
```

This removes the containers and the scratch files, including the repository. Downloaded images stay.

## References

- [Git: how commits, trees and files are stored](https://git-scm.com/book/en/v2/Git-Internals-Git-Objects)
- [git revert](https://git-scm.com/docs/git-revert)
- [GitHub: protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)
