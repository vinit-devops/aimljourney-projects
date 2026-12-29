# Grade the grader before you trust a release

**Week 8: RAG evaluation and document workflows**

## The problem

A library has an assistant that answers questions from short passages. A new version writes longer, friendlier answers. An automatic judge reads 24 questions, prefers the new version 23 to 18, and the team wants to release it. Then a visitor arrives with a bus, because the assistant said that buses can park there. The passage only mentioned cars.

A good result is a release decision that checks the judge first, compares both versions on the same questions, and looks separately at the questions the assistant shouldn't answer.

## What you will learn

- Label answers with two people and measure how much they agree.
- See why a judge that agrees 83% of the time can still be useless.
- Compare two versions question by question.
- Give a critical group of questions its own limit.
- Replace a judge with a plain rule where that works better.

## Architecture

```mermaid
flowchart LR
  A[24 questions,<br/>two versions] --> J[n8n: ask<br/>the judge]
  J --> G[Grades]
  H1[Person 1] & H2[Person 2] --> D{Same label?}
  D -- no --> T[Third person<br/>decides]
  D -- yes --> R[Reference]
  T --> R
  G & R --> E[Agreement and<br/>paired results in SQL]
  E --> S{n8n: what does the<br/>evidence allow?}
  S --> L[Label again]
  S --> F[Fix the grader]
  S --> O[Hold]
  S --> X[Release]
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Kappa | Share of equal labels | Good and bad answers are equally common. |
| Pairs on the same questions | Two averages | The versions were tested on different questions. |
| A rule for "the text does not say" | The judge for everything | Refusals are worded freely and a rule can't recognise them. |
| Third person decides | Drop unclear answers | Never. The unclear ones teach you what your rubric is missing. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [n8n](https://docs.n8n.io/) | 3.7.6 | Sustainable Use License: source-available, free for internal use, not open source | Grading and the release decision |
| [Mockoon CLI](https://mockoon.com/cli/) | 9.12.0 | MIT | The recorded judge |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Agreement, pairs, checks |

## Set up

You need Docker with Compose v2, 2 GB of free disk and 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-08-grade             # shows what would be downloaded
sh low-code/lab.sh setup week-08-grade --download  # downloads it, about 530 MB in all
```

## Run it

```sh
sh low-code/lab.sh check week-08-grade
```

Read the results in this order:

1. `expected/agreement.csv`: the two people agree on 92% of the answers, with a kappa of 0.789. The judge agrees with people on 83%, but its kappa is only 0.506. Of 13 wrong answers, it found 6.
2. `expected/scores.csv`: the judge counts 18 supported answers for the old version and 23 for the new one. People count 18 and 17.
3. `expected/paired.csv`: for people, the new version is better on 6 questions and worse on 7. When the passage has no answer, it is worse on 3 of 6.
4. `expected/decisions.csv`: the same data leads to three decisions.

| Who grades | Decision |
| --- | --- |
| The judge alone | Release |
| The judge, checked against people | Fix the grader |
| People | Hold |

To see the flows, use `sh low-code/lab.sh open week-08-grade` and go to <http://localhost:5678>. **Week 8: grade every answer** runs in the editor as it is. The second flow needs the output of the SQL step, so use `run` for the whole lab.

| File | What it is |
| --- | --- |
| `fixtures/answers.csv` | 48 answers with question, passage and kind |
| `fixtures/person_1.csv`, `person_2.csv` | Two independent sets of labels |
| `fixtures/decided_by_a_third_person.csv` | The four disagreements |
| `workflow/1-grade.json` | Judge, simple rule and final grade |
| `workflow/2-decide.json` | Your limits and the decision |
| `sql/evidence.sql` | Kappa, scores and pairs |

## Experiments

Change a file, then use `sh low-code/lab.sh run week-08-grade`. Results are in `low-code/.lab/week-08-grade-the-grader/out/`. If you change a flow in the editor, download it and replace the file in `workflow/`.

### 1. Let a rule decide

In flow 1, open **Choose the final grade**. Change `final` so that the rule decides when the kind is `no answer`, and the judge decides otherwise.

**Done when:** the grader finds 10 of 13 wrong answers, its kappa is 0.778, and all three decisions are "hold". Two checks fail, because they describe the judge without your rule. Which three wrong answers are still missed, and what do they have in common?

### 2. Move the limits after you know the result

In flow 2, open **Your limits**. Run the lab with `min_agreement` at 0.5 and then at 0.8.

**Done when:** you have seen "release" for the checked judge at 0.5 and "label again" for everybody at 0.8. Write down who should set this number, and when.

### 3. Settle one disagreement differently

"How do I renew a book?" was answered with "Online." The passage also mentions the desk. The third person accepted it. In `fixtures/decided_by_a_third_person.csv`, change `c05-old` to 0.

**Done when:** the pairs are 7 to 7 and the decision is still "hold". Write one sentence for the rubric that would have prevented this disagreement.

### 4. See how much one question can do

The judge wrongly rejected "Four weeks" for 28 days (`c12-new`). In `mock/mock.json`, set that verdict to supported.

**Done when:** the judge's pairs change from 6 to 1 to 6 to 0, and `chance_if_equal` falls from 0.125 to 0.031. A single label has moved the result across the usual 0.05 line. What does that say about 24 questions?

## Failure modes

```sh
sh low-code/lab.sh break week-08-grade
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `grader-not-checked` | The step that compares the judge with people is removed, and the new version would be released | The decision for the checked judge |
| `second-person-in-a-hurry` | One person marks everything as fine. The two still agree on 75% of the answers, but kappa is 0. | The agreement check, before anybody looks at the winner |
| `judge-changes-its-format` | The judge answers "Looks good to me!" instead of JSON for the new version | Missing verdicts are counted and never treated as a pass |

## Verify your work

- `sh low-code/lab.sh check week-08-grade` ends with "all checks passed".
- You can explain kappa to a colleague with the numbers 83% and 0.506.
- You have a release rule in three sentences, written before the next version arrives.

## What is real and what is simulated

**Real:** the flows, the handling of missing verdicts, the agreement and paired calculations, and the decisions that follow from them.

**Simulated:** the answers, the labels of all three people, and the judge. They were written by hand so that the judge likes long answers and overlooks additions. A real judge may be better or worse. The lab shows how to find out, not what you will find.

With 24 questions, only large differences are visible. The limits of 0.6 and 0 are examples, not standards.

## Cost, data and cleanup

The lab runs on your machine, needs no account and has no internet access. All data is made up.

```sh
sh low-code/lab.sh stop week-08-grade
```

## References

- [Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena](https://arxiv.org/abs/2306.05685)
- [Ragas: faithfulness](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/)
- [scikit-learn: Cohen's kappa](https://scikit-learn.org/stable/modules/model_evaluation.html#cohen-s-kappa)
- [n8n: Switch node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.switch/)
