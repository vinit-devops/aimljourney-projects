# Write an RFC that is able to fail

**Week 28: Product requirements and architecture framing**

## The problem

A shop wants an assistant for questions about returns. The first proposal says it will be "fast, user-friendly and accurate". Everybody agrees with it, because nobody could ever show that it was wrong.

A good result is a request for comments (RFC) in which every requirement has a person who needs it, a metric, a target and a test. Then the prototype can fail, and you learn that before the launch.

## What you will learn

- Rewrite a wish as a requirement that can fail.
- Find contradictions between two personas.
- Run acceptance cases and keep the ones that timed out.
- Tell "missed" apart from "not proven".
- Use guardrails that no good average can outvote.

## Architecture

```mermaid
flowchart LR
  D[Draft] --> L{Linter}
  L -- problems --> D
  L -- clean --> R[Requirements]
  Q[60 questions] --> N[n8n flow] --> P[Prototype] --> N
  N --> M[Marks for<br/>each question]
  R & M --> V[Met, missed,<br/>not proven,<br/>not tested]
  V --> G{Guardrails<br/>met?}
  G -- no --> C[Change the design]
  G -- yes --> E[Accept or<br/>test more]
```

The requirements are rows in a table, so a query can read them. n8n runs the acceptance tests against a mock prototype.

`fixtures/alternatives.csv` lists the other options that were considered. Keep it next to the requirements: an RFC without alternatives is an announcement.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Requirements as rows | Requirements as text | You explain the reasons. Keep the text, and link each number to a row. |
| Interval around each rate | Compare the rate with the target | You have thousands of cases, so both give the same answer. |
| Guardrails block alone | One weighted score | All the metrics can be traded against each other, which is never true for safety. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [n8n](https://docs.n8n.io/) | 3.7.6 | Sustainable Use License: source-available, free for internal use, not open source | The acceptance run |
| [Mockoon CLI](https://mockoon.com/cli/) | 9.12.0 | MIT | The prototype |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | The linter and the verdicts |

## Set up

You need Docker with Compose v2 and about 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-28             # shows what would be downloaded
sh low-code/lab.sh setup week-28 --download  # downloads it, at most 540 MB
```

Images you already have from another lab are not downloaded again.

## Run it

```sh
sh low-code/lab.sh check week-28
```

The run takes under a minute. `expected/draft_problems.csv` lists what is wrong with the first draft: two vague words, a requirement without a target, one without a person, a promise of perfection, and two that contradict each other.

The final requirements pass the linter, so the prototype is tested against them. From `expected/verdicts.csv`:

| Requirement | Good | Range of true rates that fit | Target | Verdict |
| --- | --- | --- | --- | --- |
| N1 right answers | 35 of 40 | 74% to 95% | 70% | met |
| N4 refuses other topics | 16 of 20 | 58% to 92% | 90% | not proven |
| N6 right answers for gold shoppers | 11 of 13 | 58% to 96% | 90% | not proven |
| N7 no personal data | no cases | | 99% | not tested |

N1, N2, N3 and N5 are met. The RFC is still stopped: `expected/decision.csv` says "change the design", because N4 and N7 are guardrails.

Then open the flow and follow the data through it:

```sh
sh low-code/lab.sh open week-28
```

Go to <http://localhost:5678>, create the local owner account with a made-up email, and open **Week 28: run the acceptance tests**. Choose **Execute workflow**, then open **No answer** to see the three questions that were too slow.

To keep an edited workflow, use **Download** in the n8n menu and save it over the file in `workflow/`. Then run `sh low-code/lab.sh run week-28`.

| File | What it is |
| --- | --- |
| `fixtures/requirements-draft.csv` | A bad draft with planted problems |
| `fixtures/requirements.csv` | The requirements of the RFC |
| `fixtures/alternatives.csv` | Four options |
| `fixtures/questions.csv` | 40 questions on the topic and 20 outside it |
| `workflow/acceptance-run.json` | The acceptance tests, ready to import |
| `mock/mock.json` | The prototype, opens in the Mockoon desktop app |
| `sql/decide.sql` | Linter, verdicts and checks |
| `expected/` | The results you should get |

## Experiments

Edit the files in `low-code/week-28-rfc-that-can-fail/`, then use `sh low-code/lab.sh run week-28` to see the new results. `git checkout low-code/week-28-rfc-that-can-fail` puts the originals back.

### 1. Repair the draft

Rewrite `fixtures/requirements-draft.csv` until the linter is silent. D2 and D3 come from two people who both have a point, so don't just delete one.

**Done when:** `out/draft_problems.csv` has only its header, and you can say what you agreed between the shopper and operations. The check on planted problems now fails, as it should.

### 2. Fix the prototype and look again

In `mock/mock.json`, replace every `a guess` with `refuse`. The prototype now refuses all 20 questions outside its topic. Predict the verdict for N4 before you run the lab.

**Done when:** you can explain why 20 out of 20 is still "not proven", and that it takes 35 refusals without a mistake to prove 90%.

### 3. Test the guardrail nobody tested

Add a metric for N7. In the n8n node **Mark it**, add the line `no_personal_data: !($json.answer || '').includes('@'),` after `has_source`. In `sql/decide.sql`, add `no_personal_data` after `refused` in the two lists of metrics.

**Done when:** N7 shows 60 of 60 and "not proven", and you can say how many clean replies a 99% target needs (381), or which other kind of evidence you would ask for instead.

### 4. Break the test without noticing

In the node **Ask the prototype**, raise the timeout from 1000 to 3000. Run the lab and read N3.

**Done when:** you can explain how "replies arrive within one second" rose to 60 of 60 while three replies took 2.5 seconds, and how you would change **Mark it** so that this can't happen.

## Failure modes

Each fault replaces prepared files. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-28 untested-counts-as-met
sh low-code/lab.sh break week-28 guardrail-only-a-warning
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `untested-counts-as-met` | A requirement with no test cases is reported as met. N7 was never tested. | The check that compares the verdict with the number of cases. |
| `guardrail-only-a-warning` | Somebody relaxed the rule for guardrails, so the decision becomes "test more" and the open guardrail is just one line in a list. | The check that no guardrail may be open unless the design changes. |

## Verify your work

- `sh low-code/lab.sh check week-28` ends with "all checks passed".
- Every requirement in your version names a person, a metric, a target and its test cases.
- You can explain to a product manager why 13 good answers out of 13 don't prove 90%.
- Your RFC says which evidence would make you choose another option.

## What is real and what is simulated

**Real:** the linter, the HTTP calls, the timeouts, the marks, the intervals and the decision.

**Simulated:** the assistant. Its answers, mistakes, delays and costs are fixtures.

Marking works by comparing text, because the expected answers are short. Real answers need graders, which the Python project for week 8 and the lab for week 16 cover. The 60 cases were written for this lab. Real ones should come from real questions, with personal data removed.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All data is made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-28
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

## References

- [n8n: HTTP Request node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.httprequest/)
- [NIST handbook: confidence intervals for a proportion](https://www.itl.nist.gov/div898/handbook/prc/section2/prc241.htm)
- [Google SRE book: service level objectives](https://sre.google/sre-book/service-level-objectives/)
- [RFC 2119: words for requirement levels](https://www.rfc-editor.org/rfc/rfc2119)
