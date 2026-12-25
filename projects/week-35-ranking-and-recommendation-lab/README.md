# Week 35: Improve search ranking and prove it on new queries

**Level:** intermediate · **Time:** 6 to 9 hours · **Needs:** Python 3.12, uv and some comfort with numpy arrays

## The problem

Lanternfield, an invented learning platform, sells 1,200 short courses. Its search matches words. Somebody types "beginner guitar chords" and misses a good course that says "first steps on six strings". The team has three proposals: search by meaning, train a ranker on clicks, and add a "you may also like" block.

Last quarter a prototype scored 93% in a notebook. It went live and nobody noticed any difference. The model had been tested on information that doesn't exist yet when a real person searches.

You'll build the system in numpy, improve it, and check the improvement in a way that would have caught that mistake.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Two-stage search | Find candidates cheaply, then rank a few of them well | `retrieve.py`, `ranking.py` |
| Outcome metrics | Report Recall@10 and NDCG@10 with an interval | `metrics.py` |
| Learning to rank | Train a pairwise ranker and add your own signal | `ranking.py` |
| Leakage and bias | Explain why click data can mislead you | `experiments.py` |
| Vector search at scale | Trade recall for fewer comparisons | `index.py` |
| Recommendation | Learn from shared views, handle newcomers, add variety | `recommend.py` |

Start with `data.py`. It decides what is possible in this small world.

## Architecture

```mermaid
flowchart LR
  query[Query words] --> bm25[BM25<br>exact words]
  query --> lsa[LSA<br>related words]
  bm25 --> union[Union of both<br>top 50 lists]
  lsa --> union
  union --> plugins[Scorer plugins<br>bm25, lsa, title, rating]
  plugins --> ranker[Pairwise<br>logistic ranker]
  ranker --> page[Top 10]
  labels[240 training queries] --> ranker
  page --> metrics[Recall and NDCG<br>on 100 other queries]
```

Two terms you'll need. **Recall@10** is the share of all useful items that appear in the first ten. **NDCG@10** also cares about the order: very useful items count for more, and a high place counts for more. The best possible order scores 1.

Latent semantic analysis (LSA) learns from item texts which words appear together. Two words for the same task end up close to each other, even if a query uses one and the course uses the other. Neural embeddings do this far better. LSA needs no download, and you can read all of it.

## Design decisions and trade-offs

**Two stages.** Computing every signal for every item is fine for 1,200 items and hopeless for 20 million. The first stage is fast and generous, the second slow and careful. The price: an item missed in stage one is gone. That's why the demo prints how many useful items are among the candidates.

**Pairs instead of grades.** The ranker learns which of two results for the same query belongs higher. That is closer to the real job than predicting a grade. It is a linear model with four weights, so you can print them and argue about them. Gradient-boosted trees such as LambdaMART usually do better once you have more signals and thousands of labelled queries.

**Plugins with one narrow contract.** A signal gets the query and candidates and returns one finite number for each candidate. A plugin that returns something else is rejected by name. Teams can add signals without touching the ranker, though each one still needs retraining and a fresh measurement.

**Queries are split, never query-item pairs.** If one query sits in both training and test, the model has seen part of the answer. Use the validation split while you try things. Look at the test split once, at the end.

**When this would be wrong.** For a few hundred documents, BM25 plus some synonyms may be all you need. Without labels or trustworthy clicks, begin with rank fusion, which needs no training.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-35-ranking-and-recommendation-lab
```

## Run it

```bash
uv run python -m w35_ranking demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The main result:

```text
                                     Recall@10   NDCG@10
  BM25 (baseline)                         0.49      0.46
  LSA                                     0.58      0.48
  rank fusion                             0.55      0.48
  learned ranker                          0.61      0.59
  Learned ranker against baseline: +0.12 recall, 95% [+0.07, +0.17]
```

Read the rest of that block too. The ranker made 18 of 100 queries worse. And 95% of the useful items were among the candidates, so most of the remaining loss happens in ranking, not in retrieval.

**What the numbers can't tell you.** The items, labels, clicks and views are invented. I wrote the generator so that useful courses often use a different word from the query, which gives LSA an advantage by design. The useful items also depend on a hidden quality that the rating partly shows, which helps the ranker. The gain is measured fairly inside this world, and says nothing about the size of the gain in yours.

Now vary things:

```bash
uv run python -m w35_ranking search --seed 1 --split validation
uv run python -m w35_ranking clicks --steepness 2
uv run python -m w35_ranking index --items 20000 --clusters 400 --probes 5,10,20,40
uv run python -m w35_ranking recommend --balance 0.8
```

On seed 1 the gain on 60 validation queries is only 0.05, and its interval includes zero. With that evidence alone you couldn't claim an improvement.

After that, design both systems on paper. Then compare your answers with [the search design](docs/search-design.md) and [the recommendations design](docs/recommendations-design.md).

## Your tasks

### 1. Add a signal of your own

Write a scorer plugin, for example the share of query words found in an item's text. Add it to `SCORERS`. Predict its effect on validation NDCG@10 before you run `search`.

**Done when:** you have validation results for seeds 35, 1 and 2 with and without your signal, and you have decided whether to keep it. Dropping it is a fine result.

### 2. Shrink the vocabulary

In `data.py`, set `WORDS_PER_TASK` to 3. Items and queries now share words far more often, which sounds like good news for BM25. Predict which system gains most, then look. Many people guess wrong.

**Done when:** you have a table with both settings, and you can explain why the distance between BM25 and LSA grew. Print the top ten for one query from both if you get stuck.

### 3. Find the leak

Read `leakage` in `experiments.py`. The offline score is 0.93 and the same model reaches 0.55 on new queries, less than a model that never had the feature. Write a check that would have stopped this release. One idea: compare the average of every feature between training queries and queries from after the launch.

**Done when:** your check fails for the "past clicks" feature, passes for the four others, and runs as a test.

### 4. Measure position bias

Run `clicks` with `--steepness` 0, 1 and 2. With 0, people look at every place equally. Notice that a model trained on clicks still loses to labels there. It only ever saw the first 20 BM25 results.

**Done when:** you can separate two effects in your own words and numbers: which results were shown at all, and which places people looked at.

### 5. Choose an index setting

Pick `--clusters` and `--probes` for 20,000 vectors so that recall is at least 0.80 with as few comparisons as you can manage. Predict the direction before each run.

**Done when:** you have at least six settings in a table, one choice, and a sentence about what changes when the catalogue doubles.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| A feature contains the answer | The leakage part of the demo | Build features only from data that existed at the time of the search |
| The ranker learns the old order | `clicks --steepness 2` | Correct for position, or show a small share in random order |
| Stage one loses the item | Lower `each` in `candidates` to 5 | Report candidate recall separately |
| A good average hides queries that got worse | "Queries better, same, worse" in the demo | Read the worst cases before release |
| The index silently returns poor neighbours | `index --probes 1` | Compare with exact search on a sample |
| Popular items crowd out everything | Remove the division in `Recommender.fit` | Correct for popularity, watch topics per list |
| A new visitor gets an empty list | Call `related([])` | Fall back to popular items |

The correction in `click_training` uses the true chance that somebody looked, because we invented it. A real system has to estimate that chance, usually by swapping results at random, and gets a noisier answer.

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-35` also checks every command and the saved output. The numbers of vectors compared are exact counts. They stand in for cost, because time depends on your machine.

## Stretch challenges

- Split the 20,000 vectors over four shards. Merge four top-10 lists and prove that you get the same result as one exact search.
- Give useful items different weights for beginners and experts, and check that both groups gain.
- Replace the linear ranker with a small tree ensemble in numpy. Compare the gain with the time it takes to explain a ranking.
- Present one of the two designs in 35 minutes to a colleague who asks what fails first.

## Optional integrations

None needed. If you replace LSA with a local embedding model, your text stays on your machine and you pay in download size and CPU time. A hosted embedding service charges per token and receives your items and every query. For real catalogues, look at the filtered approximate search in pgvector or OpenSearch before you maintain an index yourself.

## References

- [Introduction to Information Retrieval](https://www.cambridge.org/highereducation/books/introduction-to-information-retrieval/669D108D20F556C5C30957D63B5AB65C) by Manning, Raghavan and Schütze, for BM25, LSA and NDCG
- [Google's Rules of Machine Learning](https://developers.google.com/machine-learning/guides/rules-of-ml), especially the parts on training-serving skew
- [Google's recommendation systems course](https://developers.google.com/machine-learning/recommendation)
- [Faiss index documentation](https://github.com/facebookresearch/faiss/wiki/Faiss-indexes) for IVF and its relatives
- [pgvector](https://github.com/pgvector/pgvector) for `lists` and `probes` in PostgreSQL
- AIMLJourney: [ranking and recommendation](https://aimljourney.com/read/w35-ranking-and-recommendation) and [scaling vector retrieval](https://aimljourney.com/read/w35-scaling-vector-retrieval)
