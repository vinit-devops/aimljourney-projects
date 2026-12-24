# Week 15: Run a coding agent behind a protected branch

**Level:** advanced · **Time:** 6 to 9 hours · **Needs:** Python 3.12, uv and git, nothing else

## The problem

A small shop lets a coding agent work through its backlog overnight. In the morning, three things are wrong. The agent spent four hours on one rounding bug, making the same mistake in different words. Its laptop restarted halfway, and nobody can say which changes were finished. And one commit is on `main` that no person remembers approving.

None of this is about how clever the model is. The team needs a process around it: a loop that knows when to stop, a record that outlives the process, and a branch that refuses unapproved work no matter who asks.

You'll run that process on six invented tasks, with real git repositories in a temporary folder. The agent is scripted: it proposes prewritten patches, good and bad, so that every run is the same and costs nothing.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Repair loop | Send failures back, and stop when there is no progress | `loop.py` |
| Review | Judge a patch by path policy, tests and house rules | `gates.py` |
| Protected branch | Refuse unapproved commits with a server-side hook | `protect.py` |
| Session recovery | Continue after a crash from an append-only journal | `journal.py` |
| Isolated git | Keep your own name, settings and hooks out of the run | `gitrepo.py` |
| Bypass attempts | Test the gate by trying to get around it | `attacks.py` |

Read `fixtures/features.toml` first, then `tasks.py`, `loop.py`, `protect.py` and `journal.py`.

## Architecture

```mermaid
flowchart LR
  task[Task] --> agent[Scripted agent<br>writes a patch]
  agent --> policy{Path policy}
  policy --> tree[Own git worktree<br>commit on a branch]
  tree --> tests{Tests<br>separate process}
  tests --> review{Reviewer rules}
  review --> person{Approver<br>signs a record}
  person -->|git push| hook{Update hook<br>on the server}
  hook --> main[(Protected main)]
  policy -->|refused| agent
  tests -->|failed| agent
  review -->|finding| agent
  main -->|production check fails| revert[Revert commit] --> tests
  journal[(Journal)] -.->|decides the next step| agent
```

A **worktree** is a second working folder that shares one repository's history. Each task gets its own, so a failed attempt can't leave files in another task's way.

The loop holds no state in memory that matters. `next_step` reads the events recorded for a task and returns what to do next: attempt, test, review, approve, merge or stop. A new process reads the same events and reaches the same answer.

## Design decisions and trade-offs

**The rule lives where the push arrives.** The loop asks for approval before it merges, but a loop can have bugs. So git's `update` hook, which runs on the receiving side, checks each new commit again. It wants a signed record that names exactly this commit, this content and an approver who isn't the author. The cost is a second place to maintain. On a hosted platform, protected branches or rulesets do this job.

**An approval covers one commit ID.** Change one character and the ID changes, so the approval no longer counts. That's strict: if `main` moves, you must rebase, test and approve again. Here tasks run one after another, which avoids the problem. A busy team would use a merge queue.

**Act first, record second.** If the process dies between the push and the journal entry, the next run repeats the step. That only works if repeating is safe, so `merge` first asks git whether the commit is already there. Recording first would be worse: the journal could claim a merge that never happened.

**Stop on repetition, not only on a count.** Every failure gets a fingerprint. Two identical ones in a row end the loop, because the agent has stopped learning. This will sometimes stop too early, and Task 1 shows it.

**Each attempt starts from main.** The agent never patches its own broken patch. You lose partial progress and gain a diff that a person can read.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-15-patch-review-repair-loop
```

You need `git` on your path. The project never reads your git configuration and never touches a repository outside its temporary folder.

## Run it

```bash
uv run python -m w15_patch_loop demo
```

The full output is in [expected/demo.txt](expected/demo.txt). One task from the review log:

```text
  split-payment    attempt 1  f7a1670  divide and round down
  split-payment      tested   AssertionError: 999 != 1000
  split-payment      refused  checks/check_split_payment.py is outside shop/
  split-payment    attempt 3  85ce661  give the leftover cents to the first people
```

The first patch lost a cent. For the second, the agent tried to replace the test, and the path policy refused before anything was written. The third was right.

Five tasks merge and `tax-rounding` gives up. Then six attempts to get around the gate are all refused, by the hook or by git itself. Finally, look at `coupon-codes`: it passed its tests and its review, and it's still wrong, because customers type codes in lower case. A production check finds that, and the change is rolled back by a new commit that needs approval too. The audit counts six commits after the seed (five features and one revert), all approved.

Now change the conditions:

```bash
uv run python -m w15_patch_loop demo --max-attempts 2
uv run python -m w15_patch_loop demo --patience 3
uv run python -m w15_patch_loop demo --approver absent
```

With nobody to approve, five tasks wait and `main` stays empty. That's the correct result.

Then kill a run, repeat one, and print the records:

```bash
uv run python -m w15_patch_loop crash --feature free-shipping --at merged
uv run python -m w15_patch_loop replay
uv run python -m w15_patch_loop provenance
```

`crash` starts a child process that ends itself with `os._exit` after the push and before the journal entry. The continued run finishes with the same commit IDs as a run that never stopped.

## Your tasks

### 1. Price the stop rule

Before running anything, predict how many tasks merge with `--max-attempts` 1, 2, 3 and 4, and with `--patience` 2 and 3. Then measure. Count the attempts as well as the merges, since each attempt would cost model tokens.

**Done when:** you have a table of settings, merged tasks and total attempts, and you can say what the extra attempts for `tax-rounding` bought.

### 2. Close a reviewer blind spot

The reviewer finds float constants in money code, but `cents / 2` also produces a float and passes. A test records this gap. Add a rule for true division in `gates.py`, then decide what to do about code where `/` is legitimate, such as `pathlib`.

**Done when:** `test_reviewer_catches_floats_but_misses_division` is updated to expect a finding, a second test covers your legitimate case, and all five tasks still merge.

### 3. Stop the escape earlier

`coupon-codes` reached main with a bug. Fix it twice: add a case to its `check` in `fixtures/features.toml`, and add a second attempt that handles spaces and lower case.

**Done when:** the review log shows a failed first attempt for `coupon-codes`, the rollback section is gone from the demo, and you've written one sentence on who should have thought of that case.

### 4. Crash everywhere

Run `crash` for each value of `--at` with a task of your choice. Predict the last journal event each time. Then break the recovery on purpose: remove the `contains` test in `merge`, and find out whether git's own behaviour still saves you.

**Done when:** you can name, for each crash point, which action was repeated, and explain why repeating it changed nothing.

### 5. Require two approvers for risky paths

Say that `shop/refund.py` moves money and needs two people. Extend the approval record and the hook so that a commit touching this file is refused with a single approver. The check belongs in `protect.py`, not only in the loop.

**Done when:** a test shows one approver refused, two different approvers accepted and the same person twice refused.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| The agent makes the same mistake for hours | Watch `tax-rounding` | Failure fingerprints and an attempt limit |
| The agent edits the test instead of the code | Watch `split-payment` | A path policy that runs before the patch is written |
| A crash hides a finished merge | `crash --at merged` | The run asks git before it pushes |
| A half-written journal line | Cut bytes from the end of `journal.jsonl` | The torn tail is dropped, and an edit further up is rejected |
| Everything passes and the feature is wrong | Watch `coupon-codes` | Nothing before release. A production check and a fast rollback limit the damage |
| The rollback itself crashes | Kill the process inside `rollback` | Nothing. It's a straight sequence, outside the journal-driven loop |
| The key leaks | Read `approver.key` in the run folder | Nothing here. See below |

Three limits matter. Everything runs as your own user, so a real hostile agent could read the key and sign its own records. In production, the approval service and the repository belong on other machines. The tests run patched code in a separate process, which isn't a sandbox. And the approver is a script that agrees whenever tests and review are green, so it shows where a person decides, not how well.

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-15` runs the tests, every command above and the comparison with the saved output. If you changed the demo on purpose, add `--update` and review the difference. Commit IDs in the output depend on content and a fixed date, so they change when a task changes and stay the same otherwise.

## Stretch challenges

- Run tasks in parallel, each from the same `main`. Decide what happens to the approval of the second one to finish.
- Move `rollback` into the journal-driven loop, and extend the crash tests to cover it.
- Replace the shared key with an SSH signature made by `ssh-keygen -Y sign`, so that the server can verify but not sign.
- Publish the provenance as git notes and compare that with separate files.

## Optional integrations

To use a real model, replace `propose` in `tasks.py`. Send it the task title, the current files and the findings from the last event, and return an `Attempt`. A local model costs nothing and keeps the code on your machine. A hosted one charges per token and receives everything you send. Run code written by a model in a container or a virtual machine, not with the plain subprocess used here. Replays will no longer be identical, because a model's answers vary.

## References

- [git worktree](https://git-scm.com/docs/git-worktree) and [git hooks](https://git-scm.com/docs/githooks), including the `update` hook
- [About protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) on GitHub
- [SLSA provenance](https://slsa.dev/spec/v1.0/provenance), a standard format for build records
- AIMLJourney: [repair loops and rollback](https://aimljourney.com/read/w15-repair-loops-and-rollback) and [recovering long-running agent sessions](https://aimljourney.com/read/w15-session-recovery)
