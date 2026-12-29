# Prove whether hybrid search helps your questions

**Week 6: Hybrid retrieval and reranking**

## The problem

A help centre has two search boxes in testing. One matches words and finds error code E42 at once, but returns nothing for "quickest shipping". The other uses vectors and understands "quickest shipping", but can't find E42. Someone suggests combining them and adding a reranker, because everybody does that.

A good result is a table that says, question by question, what each addition fixed, what it broke, and whether 36 questions are enough to tell.

## What you will learn

- See why word search and vector search fail on different questions.
- Combine two ranked lists with reciprocal rank fusion.
- Compare methods in pairs instead of comparing averages.
- Give the reranker a time limit and a fallback that people can see.
- Pack the best passages into a fixed number of words.

## Architecture

```mermaid
flowchart LR
  Q[36 labelled<br/>questions] --> W[Word search:<br/>BM25]
  Q --> V[Vector search]
  W & V --> F[Rank fusion]
  F --> R{Reranker answers<br/>within a second?}
  R -- yes --> O[New order]
  R -- no --> K[Hybrid order,<br/>marked as degraded]
  W & V & F & O & K --> P[Paired report and<br/>context packing]
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Fuse ranks | Add up the scores | The scores are on the same scale. BM25 and cosine scores are not. |
| Vectors you can read | A real embedding model | You are choosing a model. Use its vectors and your own questions. |
| Fall back to the hybrid order | Wait for the reranker | An offline job where a late answer is fine. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [OpenSearch](https://docs.opensearch.org/latest/) | 3.10.1 | Apache-2.0 | BM25, vector search and rank fusion |
| [n8n](https://docs.n8n.io/) | 3.7.6 | Sustainable Use License: source-available, free for internal use, not open source | Running all four methods |
| [Mockoon CLI](https://mockoon.com/cli/) | 9.12.0 | MIT | The recorded reranker |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Vectors, comparison, packing |

## Set up

You need Docker with Compose v2, 5 GB of free disk and 4 GB of free memory. OpenSearch is the largest download in the first weeks. From the repository root:

```sh
sh low-code/lab.sh setup week-06             # shows what would be downloaded
sh low-code/lab.sh setup week-06 --download  # downloads it, about 1.4 GB in all
```

## Run it

```sh
sh low-code/lab.sh check week-06
```

`expected/scores.csv` counts how often the right passage came first, out of 12 questions of each kind:

| Method | Exact words | Other words | Both | All 36 | Mean reciprocal rank |
| --- | --- | --- | --- | --- | --- |
| Words (BM25) | 12 | 1 | 11 | 24 | 0.681 |
| Vectors | 6 | 11 | 10 | 27 | 0.852 |
| Hybrid | 10 | 7 | 10 | 27 | 0.866 |
| Hybrid and reranker | 11 | 10 | 11 | 32 | 0.944 |

Now read `expected/paired.csv`. Against vectors, hybrid was better on 4 questions and worse on 4 others. Its slightly higher average doesn't mean it helped. What hybrid did do is bring the right passage into the top three for every question, which neither single method managed.

`expected/places.csv` lists every question. An empty cell means the passage wasn't found at all.

To see the flow, use `sh low-code/lab.sh open week-06` and go to <http://localhost:5678>. `open` prepares the files the flow reads, so you can execute it there. Use `run` for the whole lab with its checks.

| File | What it is |
| --- | --- |
| `fixtures/` | 24 passages, 36 labelled questions, the concept list and the context budget |
| `workflow/compare-searches.json` | The index, the fusion pipeline and all four methods |
| `mock/mock.json` | Recorded reranker scores |
| `sql/prepare.sql` | Builds the vectors |
| `sql/report.sql` | Scores, pairs, packing and checks |

## Experiments

Change a file, then use `sh low-code/lab.sh run week-06`. Results are in `low-code/.lab/week-06-does-hybrid-search-help/out/`.

### 1. Halve the context

Change `context_words` from 40 to 20 in `fixtures/settings.csv`. Predict which method loses the fewest answers.

**Done when:** you have the four new numbers from `context.csv` (24, 32, 31 and 33 answers), and can explain why the order of the first two or three results suddenly matters so much.

### 2. Fix a question in the right place

"How do I get my money back" (q13) has the refund passage `d06` first in the vector list, but only third in the hybrid list. First remove the line `returns,back` from `fixtures/concepts.csv` and run the lab. Nothing improves. Look at the `words` row for q13 in `rankings.csv` to see why. Put the line back, then reword the passage in `fixtures/passages.csv`:

```
d06,"You get your money back five days after we receive the parcel. This is your refund."
```

**Done when:** hybrid puts `d06` first, you have compared all 36 lines of `places.csv` with the expected file, and you can say which of the two searches caused the problem. The recorded reranker still puts the wrong passage first. Why?

### 3. Ask whether the difference is luck

Hybrid beat vectors on 4 questions and lost on 4. Against words it won 11 and lost 4. Treat each differing question as a coin toss.

**Done when:** you have both probabilities, 1.0 for 4 against 4 and about 0.12 for 11 against 4, and a sentence for the team. Which claim would you still not make?

### 4. Decide what a late reranker is worth

Four of the 36 reranker calls take too long. In `mock/mock.json`, change the pattern `^q(05|14|21|32)$` so that all questions are late.

**Done when:** check 4 fails because it expects four late calls, the reranked results equal the hybrid ones, and you can say what users would notice, which number on a dashboard would show it, and how long you would wait before you turn the reranker off by itself.

## Failure modes

```sh
sh low-code/lab.sh break week-06
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `no-synonyms` | The vectors know only appliance names, like an embedding model that was never trained on your words. Fusion then mixes good results with bad ones and drops ten answers from the context. | Results split by kind of question |
| `no-fallback` | A late reranker returns an empty list, and the user gets no passages | The check that compares degraded answers with the hybrid order |

## Verify your work

- `sh low-code/lab.sh check week-06` ends with "all checks passed".
- You can name one question that fusion made worse and explain it from the two input lists.
- Your recommendation says for which kind of question you would add vectors, fusion and a reranker, and what evidence is still missing.

## What is real and what is simulated

**Real:** the OpenSearch index, BM25, the vector search, the rank fusion, the time limit, the fallback, and every rank in the report.

**Simulated:** the vectors and the reranker. Each vector counts words from a hand-made list of 20 concepts, so you can see why something matched. The reranker returns recorded scores that are right except for two questions. Real models behave differently, so don't reuse these numbers. The questions were written for this lab and are more evenly split than real ones.

## Cost, data and cleanup

The lab runs on your machine, needs no account and has no internet access. All passages are made up.

```sh
sh low-code/lab.sh stop week-06
```

## References

- [OpenSearch: hybrid search](https://docs.opensearch.org/latest/vector-search/ai-search/hybrid-search/index/)
- [OpenSearch: score ranker processor](https://docs.opensearch.org/latest/search-plugins/search-pipelines/score-ranker-processor/)
- [OpenSearch: k-NN query](https://docs.opensearch.org/latest/query-dsl/specialized/k-nn/index/)
- [Reciprocal rank fusion and a worked example](https://www.elastic.co/docs/reference/elasticsearch/rest-apis/reciprocal-rank-fusion)
- [Mockoon: response rules](https://mockoon.com/docs/latest/route-responses/dynamic-rules/)
