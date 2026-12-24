# Week 8: Find out whether graph retrieval really helped

**Level:** intermediate · **Time:** 5 to 8 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

Larkfield Robotics has an assistant that answers staff questions from 28 short internal pages. It struggles with questions that need two pages. "Which company hosts the cluster behind the Billing service?" needs the service page to find the cluster, then the cluster page to find the host.

An engineer adds graph retrieval, which follows names from page to page. The demo looks great. Before anyone pays to run it, three questions need answers. Is it better, or did someone pick good examples? Does the automatic grader deserve trust? And are the labels right?

A good result is a comparison you'd bet on: the same questions for both designs, settings chosen without peeking, each failure given a cause, and known limits on the grader.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Labelled datasets | Version cases, split them safely and apply corrections | `dataset.py` |
| Retrieval metrics | Choose between recall, "found everything", MRR and nDCG | `metrics.py` |
| Graph retrieval | Build a name graph and walk it from the question | `retrieve.py` |
| Groundedness | Grade an answer claim by claim | `grader.py` |
| Grader quality | Compare a grader with human labels using kappa | `metrics.py`, `claims.json` |
| Diagnosis | Name the stage that failed for each wrong answer | `experiment.py` |

Read the files in this order: `dataset.py`, `retrieve.py`, `answer.py`, `grader.py`, `metrics.py`, `experiment.py`.

## Architecture

```mermaid
flowchart LR
  data[dataset-v1.json<br>56 labelled questions] --> split{split by<br>question family}
  split -->|26 dev| tune[choose settings]
  split -->|30 test| run[run once]
  pages[passages.json<br>28 pages] --> vector[vector scores]
  pages --> graph[name graph + walk]
  vector --> tune
  graph --> tune
  tune --> run
  run --> writer[answer writer<br>quotes sentences]
  writer --> grader[grader<br>checks each claim]
  grader --> report[metrics, wins,<br>losses, causes]
  human[claims.json<br>36 human labels] --> check[check the grader]
  review[corrections.json] --> v2[dataset v2]
  data --> v2
```

The answer writer is a rule-based stand-in for a language model. It quotes the best-matching sentence from each retrieved page and never sees the labels. A second version, called `careless`, also changes some numbers.

## Design decisions and trade-offs

**Split by question family.** "How quickly must billing recover?" and "What is the recovery target for billing?" are one question worded twice. With one on each side, you'd tune on the test. The split hashes a family name, so it never changes when cases are added.

**Require every needed page.** Recall gives half credit for one page out of two. A chained question with half its evidence can't be answered, so the report also shows how often everything was found.

**Count correct answers generously, and say so.** The writer quotes four sentences and an answer counts if any of them contains the expected text. That's kinder than a real user would be. It suits this lab because it separates "the evidence never arrived" from "the wrong sentence was quoted".

**Use a grader you can read.** This one compares words and numbers. A model used as a judge would handle rewording far better. It would also cost money, vary between runs and have mistakes that are harder to list. Either way you'd check it against human labels, which is the skill to practise.

**Never edit a dataset in place.** Corrections create version 2, which records the hash of version 1. A correction carries the hash of the label the reviewer saw, so it's refused if that label has changed since.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-08-rag-evaluation-lab
```

## Run it

```bash
uv run python -m w08_rag_eval demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The comparison:

```text
  every needed passage in top 4             0.84          0.96
  mean reciprocal rank                      0.96          0.91
  answer correct                            0.70          0.80
  answered an unanswerable one              1.00          1.00
  multi_hop answers correct                 0.60          0.90
```

Graph retrieval gets 9 of 10 chained questions right instead of 6. It also puts the first useful page slightly lower on average. Neither design ever declines, so all five questions with no answer get one anyway. The tuning step tried several "refuse if the best match is weak" levels and rejected them all: "What does the Mule robot cost?" matches the Mule page better than many good questions match theirs.

Then look at the line `graph broke 1: q40`:

```bash
uv run python -m w08_rag_eval explain q40
```

The graph found the right supplier. The label was wrong: someone had copied the answer for a different one. On dataset v2 the vector score falls from 0.700 to 0.667 and the graph score rises from 0.800 to 0.833. Neither system changed.

Now vary how many pages the writer gets:

```bash
uv run python -m w08_rag_eval compare --k 2
uv run python -m w08_rag_eval compare --k 8 --writer careless
uv run python -m w08_rag_eval grade --threshold 0.8
```

With two pages, the graph is worse on chained questions, 0.20 against 0.50, because near neighbours push the answer out. With eight and the normal writer, both designs get every chained question right. The graph earns its place only in between.

## Your tasks

### 1. Map where the graph helps

Run `compare` for `--k` 1, 2, 3, 4, 6 and 8. Before you start, sketch the two curves you expect for `multi_hop answers correct`.

**Done when:** you have a six-row table for both designs and one paragraph saying which you'd ship if each extra page costs tokens.

### 2. Teach the grader about "not"

The grader accepts "The Dray robot must carry open liquids" because "not" is easy to miss when you count words. Add a check for negation in `grader.py`.

**Done when:** negation mistakes drop from 4 to 1 or fewer, no group in the table gets worse, and a new test covers a sentence where "no" is harmless.

### 3. Pick a threshold you can defend

Run `grade` at 0.3, 0.6, 0.8 and 1.0. Predict which mistakes each step removes and which it adds. No single setting fixes the rewording and the swapped names together.

**Done when:** you have a table of accuracy, kappa and unsupported claims accepted, and a choice that names the more expensive mistake for a real user.

### 4. Review ten answers yourself

Run `explain` on ten cases of your choice. Where you disagree with a label, write a correction in the format of `corrections.json`. The `case_digest` function gives you the hash.

**Done when:** `apply_corrections` accepts your file, a test proves it refuses the same file when a hash is out of date, and you can say how much each score moved.

### 5. Make the system decline

Similarity can't tell "this page mentions the robot" from "this page has the price". Replace the refusal rule in `experiment.py` with a better signal, such as whether the best sentence contains the kind of thing being asked for. Tune on dev only.

**Done when:** the system declines at least two of the five unanswerable test questions and you report how many good answers it lost.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Settings are tuned on the test questions | Swap `dev` and `test` in `compare` | `tune` only ever receives dev cases |
| "100% grounded" is read as "correct" | The `claims graded as grounded` row next to `answer correct` | Both are reported, and a test keeps them apart |
| Label mistakes are blamed on the system | `explain q40` | Corrections with reasons, and scores tied to a version |
| The grader waves through a swapped name | The `swap` line, 4 of 4 wrong | Nothing in the grader. The human labels tell you |
| One reviewer overwrites another | Two corrections for one case | The whole batch is refused |
| A small test set makes noise look like progress | Three questions decide the result | Nothing here. Week 16 adds intervals |

Keep the last row in mind. With 30 test questions, one case moves the score by more than 3 points. The human labels are also a hard set, built around known traps, so the kappa of 0.00 describes those traps and not everyday answers. One person, the author of this project, wrote the pages, the questions, all 36 "human" labels and the label mistakes that version 2 corrects. Real labels come from several people who sometimes disagree.

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-08-rag` runs the tests, every command above and the comparison with the saved output. Several tests use Hypothesis, which invents rankings and checks rules that must hold for all of them, such as recall never falling when you look deeper.

## Stretch challenges

- Have two people label the same 36 claims and compute their agreement. A grader can't be expected to beat it.
- Weight graph edges by how rare the name is, then check whether `--k 2` still hurts.
- Add a summary for each group of linked pages, which is the part of GraphRAG this project leaves out.
- Report results by question kind with a minimum group size, and hide groups too small to mean anything.

## Optional integrations

**A model as the grader.** Give a model one claim and its evidence, ask for supported or unsupported, and run it over `claims.json`. A local model costs nothing and keeps the text on your machine. A hosted one charges per token and receives the claims and passages, so stay with these invented ones. No adapter is included.

The graph here is a small teaching version. Microsoft's GraphRAG uses a language model to extract entities and relations, groups them into communities and writes summaries for broad questions. This project extracts capitalised names and only follows links.

## References

- [GraphRAG documentation](https://microsoft.github.io/graphrag/) and [the GraphRAG paper](https://arxiv.org/abs/2404.16130)
- [RAGAS: automated evaluation of retrieval augmented generation](https://arxiv.org/abs/2309.15217)
- [Hypothesis documentation](https://hypothesis.readthedocs.io/)
- [Cohen's kappa in scikit-learn](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.cohen_kappa_score.html)
- AIMLJourney: [RAG evaluation metrics](https://aimljourney.com/read/w08-rag-evaluation-metrics) and [faithfulness and groundedness](https://aimljourney.com/read/w08-faithfulness-and-groundedness)
