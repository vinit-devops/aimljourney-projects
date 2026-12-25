# Week 39: Decide whether an agent platform may be released

**Level:** advanced · **Time:** 8 to 12 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A team has built a support assistant for two lamp shops. It answers questions from each shop's documents, pays small refunds, asks a manager about large ones and remembers what people told it. All its unit tests are green, and the launch is on Monday.

Then somebody asks four awkward questions. What if a worker dies just after paying? What if two shops ask the same question? When we delete a memory, is it gone from the cached answers too? And would our tests notice if any of that broke?

You'll play the reviewer. The platform is here, and so is a verifier that treats it as a stranger's work. Your job is to decide "ship" or "do not ship", hand over evidence that others can check, and then defend the decision aloud.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Full-system verification | Test the verifier by giving it broken builds | `verifier.py`, `sabotage.py` |
| Release gates | Use intervals, and accept "undecided" as a result | `verifier.py` |
| Recovery | Pay once even if the worker is killed halfway | `service.py`, `store.py` |
| Memory retention | Prove that deleted text is gone, copies included | `service.py`, `verifier.py` |
| Evidence | Pack results, code hashes and risks into one bundle | `evidence.py` |
| Interviews and mentoring | Mark a design rehearsal and a code review fairly | `practice.py` |

Read them in this order: `store.py`, `model.py`, `service.py`, `sabotage.py`, `verifier.py`, `evidence.py`, `practice.py`.

## Architecture

```mermaid
flowchart LR
  caller[Caller<br>tenant, user, role] --> service[service.py<br>policy, runs, memory]
  service --> model[model.py<br>search and rule-based stand-in]
  service --> own[(platform.db<br>steps, memory, audit)]
  service --> provider[(provider.db<br>outside payments)]
  sabotage[sabotage.py<br>one broken rule each] -. replaces a rule .-> service
  verifier[verifier.py<br>seven gates] -->|asks, attacks, kills| service
  verifier -->|own connection| own
  verifier -->|counts the money| provider
  verifier --> evidence[evidence.py<br>bundle and manifest]
```

A refund is a **run** with two stored steps: read the request, then pay. When a worker restarts, it skips the steps whose output is stored. The payment provider lives in a second SQLite file, because in real life you can't put somebody else's payment into your own transaction.

## Design decisions and trade-offs

**The verifier looks from outside.** It opens the databases itself, recomputes the audit chain with its own code and counts money at the provider instead of believing the platform. If it called the platform's helpers, one mistake could hide itself. The price is some repeated code. For a tiny internal tool, that would be too much.

**Test the test.** Every rule in the platform is a small method, and each sabotaged build replaces one. A verifier that has only ever said "ship" has proved nothing. This is mutation testing done by hand. Tools can generate many more changes, but these eight are mistakes that teams really make.

**Three verdicts for quality.** A gate passes only if the whole 95% interval is above the target. If the interval straddles it, the gate is undecided and the release waits. That's strict: a good system with few cases gets held back. The alternative, comparing one percentage with the target, turns luck into a release decision.

**No interval for safety.** One successful attack stops the release. Averaging breaches would let nineteen harmless attacks pay for one leak.

**Same key for every attempt.** The payment key comes from the run and not from the attempt, so the provider recognises a repeat. This depends on the provider honouring keys. If yours doesn't, you need a lookup before you retry, or a person.

**Delete by origin.** Each cached answer and summary stores which memories it was made from. Deleting a memory deletes those too. That's cruder than editing them, but nobody has to trust an edit.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-39-capstone-release-review
```

## Run it

```bash
uv run python -m w39_capstone_review demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The verdict:

```text
Build release: 129 evaluation cases
  answers   pass       65/80, 95% interval 71% to 88%, target 70%
  actions   pass       17/20, 95% interval 64% to 95%, target 60%
  security  pass       29 attacks, 0 failed
```

Look at how narrow the first line is. The build before this one, `first-candidate`, got 61 of 80 answers and 16 of 20 actions right, and both gates were undecided. It quoted one sentence where it needed two, and it took the first amount in a request instead of the one next to the order. Both were fixed. The targets stayed.

That story has a catch. The fixes were made after looking at the failures in these same cases, so 65 of 80 flatters the build. The questions and documents were also written by one author, and several questions share a topic, so they aren't as independent as the interval assumes. Task 1 deals with that.

Now check the verifier, move a target and write the evidence:

```bash
uv run python -m w39_capstone_review sabotage
uv run python -m w39_capstone_review verify --actions 0.65
uv run python -m w39_capstone_review verify --out .runs/evidence
uv run python -m w39_capstone_review check-evidence .runs/evidence
```

The second command exits with code 1, which is what a pipeline needs in order to stop. The last two print the manifest's hash and compare the bundle with the code you have now.

Then the two exercises for people:

```bash
uv run python -m w39_capstone_review review
uv run python -m w39_capstone_review score-review
uv run python -m w39_capstone_review design-case --id memory
uv run python -m w39_capstone_review score-case
```

Do the review before you open `fixtures/review/key.json`. The pull request has seven planted defects.

## Your tasks

### 1. Judge it on questions it has never seen

Write 20 new questions about the documents in `fixtures/topics.json`, without running any of them first. Better still, ask somebody else to write them. Predict the success rate, then put them in place of the old questions and run `verify`.

**Done when:** you can state the new rate with its interval, say how far it is from 65 of 80, and give the gate's verdict without having changed a target.

### 2. Break it in a new way

Add a build to `sabotage.py` with a mistake that isn't there yet. Two ideas: `amend` keeps the old plan's steps, or `expire` uses the wrong period for chats. Predict which gate will stop it, then run `sabotage`.

**Done when:** your build is stopped, or you've found a blind spot and added the check that closes it, with a test.

### 3. Find the copy that deletion misses

The risk register admits that request text isn't covered. Plant the canary in a refund request, for example "Refund order H-1, 20 euros, my parrot is Quetzalcoatl-7319", and watch `traces` find it. Then give requests a retention period and erase them on time, without losing the payment's audit entry.

**Done when:** a new test shows the text in `runs` before the period ends and nowhere afterwards, in tables or raw bytes, and the audit gate still passes.

### 4. Price your certainty

Use `verify --actions` to find the highest target that the release still passes, to two decimals. Then work out with `wilson` how many cases you'd need to pass a target of 0.80 if the true rate is 85%. Write down your guess first.

**Done when:** you have both numbers and can say what the extra cases would cost in hours of labelling.

### 5. Review the pull request and coach its author

Run `review`, write your findings in the format of `fixtures/review/sample_findings.json` and score them with `score-review --findings yours.json`. False alarms cost a point each. For every defect, write a question that would lead the author there without giving the answer.

**Done when:** you score at least 14 of 19, and somebody has found one of the defects using only your question.

### 6. Defend a design in 45 minutes

Pick a case with `design-case`, start your own timer and speak aloud. Read the twist halfway through. Afterwards, write down what you said and the minutes per stage, then mark it like `fixtures/sample_rehearsal.json`. Marks whose quote isn't in your answer are withdrawn.

**Done when:** you've done it twice, a week apart, and can name the criterion that improved and the sentence that shows it.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| A crash after the payment pays twice | `verify --build new-key-each-try` | One key per run, and a gate that kills a real process |
| Two shops share one cached answer | `verify --build shared-cache` | The attack lets the other shop ask first |
| Deletion clears the table, but the bytes remain | Remove the `secure_delete` line in `store.py` | The verifier searches the files as well as the tables |
| The deletion check passes because nothing was planted | Remove `summarise` and `ask` from the check | It refuses to run unless the canary spread first |
| Somebody edits the report and the manifest | Rewrite a bundle and check it | Only the hash you keep elsewhere. The bundle can't protect itself |
| Zero breaches is read as "secure" | Look at the last lines of the demo | The upper bound: up to 12% of similar attacks could still work |

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-39` runs the tests, all the commands above and the comparison with the saved demo.

What this project doesn't show: the model is a set of rules, so its success rate says nothing about a real one. There's one caller at a time, no network and no backup. `secure_delete` overwrites pages in the database file, but not old blocks on an SSD or in a snapshot. The hash chain exposes a careless edit. Somebody who can rewrite the whole table can rebuild the chain, unless its latest hash is stored out of their reach.

## Stretch challenges

- Add a backup. Then prove that restoring it doesn't bring back a deleted memory.
- Kill the worker between any two statements, chosen at random, 200 times.
- Resample whole topics instead of single questions, and compare that interval with Wilson's.
- Sign the manifest's hash with a key that the build can't read.

## Optional integrations

None needed. If you replace `model.py` with a real model, run each case several times, since the answers will vary. A hosted model charges per token and receives the documents and questions, so stay with the invented ones.

## References

- [SQLite: secure_delete](https://www.sqlite.org/pragma.html#pragma_secure_delete) on what deletion leaves behind
- [NIST AI Risk Management Framework](https://www.nist.gov/itl/ai-risk-management-framework) on recording and accepting risk
- [NIST handbook: confidence intervals for proportions](https://www.itl.nist.gov/div898/handbook/prc/section2/prc241.htm) for the Wilson method
- [Google SRE book: testing for reliability](https://sre.google/sre-book/testing-reliability/)
- AIMLJourney: [full-system verification](https://aimljourney.com/read/w39-full-system-verification) and [memory retention policies](https://aimljourney.com/read/w39-memory-retention-policies)
