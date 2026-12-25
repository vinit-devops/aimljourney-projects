# Week 24: Stop a bad release four different ways

**Level:** advanced · **Time:** 6 to 10 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A team runs an answer service for several customers. Releases go out when the tests are green and somebody feels good about them. In one quarter that let through a cache that showed one customer another customer's text, a change that made the service crawl at noon, and a backup job that had quietly stopped saving half the data.

Each problem was visible beforehand, if anyone had looked in the right place. No single test suite would have found all three.

You'll run four suites against a small but real service, combine them in one gate, and learn where the gate itself is blind.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Quality gates | Compare two releases on the same questions with an exact test | `quality.py` |
| Security regression | Keep attacks as tests, with no averages | `security.py` |
| Load and profiling | Find a bottleneck and prove the fix changed nothing else | `load.py` |
| Recovery | Restore a real backup and measure what's gone | `recovery.py` |
| Release decisions | Combine the suites with an error budget | `gate.py` |

Begin with `service.py`. It's the system under test, and each switch in `Release` turns a real behaviour on or off.

## Architecture

```mermaid
flowchart LR
  candidate[Candidate release] --> quality[quality.py<br>130 questions, paired with v1]
  candidate --> security[security.py<br>18 attacks]
  candidate --> load[load.py<br>2,000 requests, simulated queue]
  candidate --> recovery[recovery.py<br>crash, restore, verify]
  quality --> gate{gate.py}
  security --> gate
  load --> gate
  recovery --> gate
  budget[Error budget] --> gate
  gate -->|no reasons| ship[Ship]
  gate -->|any reason| block[Block and say why]
  gate --> dashboard[dashboard.py]
```

A bad release here isn't a number typed into a table. `v2-shared-cache` really shares its cache, `v2-slow` really reads every document for each question, and `v2-small-backup` really leaves out a table.

## Design decisions and trade-offs

**Each suite has its own kind of limit.** Quality has a floor and a comparison with the current version. Security has zero tolerance. Load and recovery have fixed limits agreed in advance. One combined score would let a fast release pay for a leak.

**Compare the same questions.** Both versions answer all 130, so only questions whose result changed say anything. The exact McNemar test asks: if the release were neutral, how likely is a split at least this bad? With 4 broken and 0 fixed, that's 1 in 16.

**Not significant is not the same as fine.** A drop that might be chance becomes a warning. Blocking on every wobble teaches people to ignore the gate. Ignoring wobbles lets quality slide a little each time, which is why there's also a floor.

**A fresh service for every attack.** Otherwise one attack can warm a cache and change the result of the next.

**Two kinds of load test.** The gate counts the words each request really reads, turns that into simulated service time and replays it through a simulated queue. The result repeats exactly, so it can gate. The `load` command measures real time on your machine. Those numbers are honest and noisy, and nothing depends on them.

**A backup counts once it has been restored.** The drill opens the file, compares each table with a digest taken from the live database, and asks the restored service one real question.

**A spent budget freezes features only.** An availability target of 99.5% allows some failures. When they're used up, work that restores reliability may still ship.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-24-release-hardening-suite
```

## Run it

```bash
uv run python -m w24_hardening demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The dashboard:

```text
Release          Quality  Broke/fixed  Attacks held  p95 (sim)  RPO     Decision
v2-synonyms      82%      0/8          18/18         5 ms       7 min   ship
v2-retry-fix     75%      0/0          18/18         5 ms       7 min   ship
v2-no-plurals    53%      29/0         18/18         5 ms       7 min   BLOCK quality
v2-ignores-bin   72%      4/0          18/18         5 ms       7 min   ship
v2-shared-cache  77%      0/2          15/18         5 ms       7 min   BLOCK security
v2-slow          75%      0/0          18/18         399 ms     7 min   BLOCK load
v2-small-backup  75%      0/0          18/18         5 ms       52 min  BLOCK recovery
```

RPO, the recovery point objective, is how many minutes of writes a crash may cost. RTO, the recovery time objective, is how long restoring may take.

Two rows deserve a second look.

`v2-shared-cache` scores *higher* on quality than v1 while leaking text between customers. The quality cases check which document was found, and both customers have a document called `phone`. Only the security suite sees whose text came back.

`v2-ignores-bin` ships although it's truly worse. It broke four questions, and four isn't enough evidence. The `power` command shows how common that is.

**What is simulated.** Latency in the dashboard, the length of each restore step and the availability history are invented or simulated. The questions are generated from templates by this project's author, who also wrote the defects, so expect the gate to look better here than on real releases. The answers, attacks, backups and restores really run.

Go through the suites one at a time:

```bash
uv run python -m w24_hardening gate v2-slow --rps 20
uv run python -m w24_hardening load
uv run python -m w24_hardening profile v2-slow
uv run python -m w24_hardening profile v1
uv run python -m w24_hardening power --broken 0.06 --fixed 0.02 --cases 50 130 300 600
uv run python -m w24_hardening recovery --backup-every 30 --crash-at 52
uv run python -m w24_hardening dashboard
```

In the profiles, look at the call count of `words`: 51,584 calls for 500 requests in `v2-slow`, 124 in `v1`. The count is the same on every machine, and the seconds aren't. Note that `v2-slow` fails even at 20 requests a second, with a simulated p95 of 45 ms. The queue at 100 requests a second turns that into 399 ms.

## Your tasks

### 1. Predict the cost of a quiet regression

Before running `power`, guess how often 130 cases notice a release that breaks 6% of answers and fixes 2%. Then find the number of cases that notices it in at least 80% of runs.

**Done when:** you've written down your guess, the measured rate, the size you need, and what labelling that many cases would cost your team.

### 2. Make the quality suite see the leak

Change `Case` and `run_cases` so an answer counts only if its text belongs to the right tenant.

**Done when:** `v2-shared-cache` is blocked for quality as well as security, the score of `v1` is unchanged, and a test covers it.

### 3. Add an attack that wins

Find a weakness the 18 attacks miss. Two places to start: a tenant's cache grows without limit, and documents that contain instructions are returned word for word. Write the attack first and watch it succeed. Then fix the service.

**Done when:** the attack fails against the fixed service, still succeeds against the old behaviour in a test, and quality hasn't moved.

### 4. Lose less data

Run `recovery` with intervals of 5, 15, 30 and 60 minutes and predict the lost writes each time. Then ship every write to a second file as it happens and replay that file after the restore.

**Done when:** a crash at minute 52 with a 30 minute interval loses at most one write, and a half-written last line in the file doesn't stop the restore.

### 5. Put the gate in front of a change

Add a release of your own to `fixtures/releases.json`, with a new switch in `service.py` that improves synonym questions without breaking others.

**Done when:** the gate ships it, the improvement shows as fixed cases, and you can say whether it would be significant in the other direction.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| An average hides a leak | `v2-shared-cache` in the demo | A security suite with zero tolerance |
| A real regression looks like chance | `v2-ignores-bin` in the demo | A warning, a floor and more cases |
| Fine alone, unusable under load | `gate v2-slow` at 20 and at 100 requests | A queue, not only the time of one request |
| The backup is incomplete | `v2-small-backup` in the demo | Digests taken from the live database |
| The backup file is damaged | The damaged-file test | An integrity check before use |
| An attack passes because it can't fail | The broken-service test | The attacks run against a service that should lose |
| Many small drops add up | Make each release ignore one more word and compare it with the one before | The floor, though only near the end |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-24-release` runs the tests, every documented command and the demo comparison.

One test points the attacks at a deliberately broken service and requires at least 13 of 18 to succeed. Do this for your own security tests too. A test that can't fail tells you nothing.

## Stretch challenges

- Gate on several quality metrics at once and correct for the extra chances of a false alarm.
- Report quality per question style and block when one style collapses while the average holds.
- Give the load test a burst at noon and find out how long the queue takes to drain.
- Store each verdict in SQLite and plot quality across releases.

## Optional integrations

None needed. To save the dashboard, add `--out .runs/dashboard.html` to the `dashboard` command and open the file. To load a deployed service you'd use a tool such as [k6](https://grafana.com/docs/k6/latest/) or Locust, against an environment you own. Load tests against a hosted model cost money per request and can hit rate limits that other users share.

The gate would sit in your CI system, which reads the exit status of `gate`: 0 to ship, 1 to block.

## References

- [Google SRE book: embracing risk](https://sre.google/sre-book/embracing-risk/) and the [example error budget policy](https://sre.google/workbook/error-budget-policy/)
- [SQLite backup API](https://www.sqlite.org/backup.html)
- [Python profilers](https://docs.python.org/3/library/profile.html)
- [OWASP Top 10 for LLM applications](https://genai.owasp.org/llm-top-10/) for more attack ideas
- AIMLJourney: [release gates](https://aimljourney.com/read/w24-release-gates) and [significance testing](https://aimljourney.com/read/w24-significance-testing)
