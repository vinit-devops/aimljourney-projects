# Week 6: Prove whether hybrid search helps your queries

**Level:** intermediate · **Time:** 7 to 10 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

An invented maker of office routers has a support library with 144 short passages. Technicians search it for error codes such as `BZ-5101`. Customers type "no wifi, how do I bring it back". Keyword search handles the first kind and vector search handles the second.

"Combine them" is standard advice, and the team is ready to ship it. But nobody has checked it on their own questions. Does combining help everyone, or does it trade one group's results for another's?

You'll build each stage, label the queries, and look at what happens to every one of them. On this library, plain hybrid search turns out to be worse than vectors alone. Finding that out before release is the point of the project.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| BM25 | Score keyword matches by rarity, repetition and length | `lexical.py` |
| Hybrid search | Fuse rankings that use different scales | `engine.py` |
| Reranking | Train a small second-stage scorer and know its ceiling | `engine.py` |
| Contextual chunks | Restore what a chunk lost when it was cut out | `corpus.py`, `engine.py` |
| Context packing | Fill a token budget sensibly | `packing.py` |
| Rate limits | Pace calls to a service that refuses bursts | `pipeline.py` |
| Paired comparison | Separate a real gain from luck | `evaluate.py` |

Read `corpus.py` first, then `lexical.py`, `dense.py` and `engine.py`. The last three modules stand alone.

## Architecture

```mermaid
flowchart LR
  library[knowledge.json] --> chunks[corpus.py<br>144 chunks]
  chunks --> context[add product,<br>problem, section]
  context --> bm25[lexical.py<br>BM25]
  context --> dense[dense.py<br>learned vectors]
  tickets[old tickets] --> dense
  query[query] --> bm25
  query --> dense
  bm25 -- top 20 --> fuse[rank fusion]
  dense -- top 20 --> fuse
  fuse --> rerank[reranker]
  rerank --> pack[packing.py<br>token budget]
```

Everything here is computed for real except the remote embedding service in part 6, whose delays and refusals are scripted on a simulated clock.

The vectors come from latent semantic analysis, a classic method that learns which words occur in the same texts. It learns "wifi" from 28 old support tickets and is far weaker than a modern embedding model. The same author wrote the tickets and the test queries, so the paraphrase scores are probably flattering. The reranker is a five-feature linear model trained on generated queries about other documents, standing in for a neural cross-encoder.

## Design decisions and trade-offs

**Fuse ranks, not scores.** BM25 scores have no upper limit and cosine similarity stops at 1. Reciprocal rank fusion gives each chunk 1 / (60 + position) from each list and adds them. You lose the information that one method was very sure. With labelled queries, learned weights can do better.

**Add context before indexing.** "Set the keepalive interval to 10 seconds" doesn't name its product. Prefixing the product, problem and section fixes that. Here the prefix comes from data we already have, which costs nothing. When documents lack that structure, a language model can write it, at the cost of a call for every chunk.

**Retrieve 20, then rerank.** The reranker looks at the query and a chunk together, which is too slow to do for a whole library. It can only reorder what it's given, so the first stage sets the ceiling.

**Pace and cap.** A semaphore limits calls in flight, and a pacer limits calls per second. A service can refuse you for either, so you need both.

**Compare query by query.** Two averages can match while half the users get worse results. The randomisation test asks how often a difference this large would appear if the methods were equally good.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-06-hybrid-search-benchmark
```

## Run it

```bash
uv run python -m w06_hybrid_search demo
```

The full output is in [expected/demo.txt](expected/demo.txt). With context added:

```text
  method   recall@5    MRR        code       words  paraphrase
  bm25          69%   0.61        1.00        0.93        0.16
  dense         86%   0.70        0.80        0.93        0.48
  hybrid        75%   0.63        0.83        0.93        0.30
  rerank        78%   0.70        1.00        0.93        0.38
```

Recall@5 is the share of queries whose right chunk is in the top five. MRR (mean reciprocal rank) averages 1 / position, so first place counts 1 and fourth counts 0.25.

Now the paired view:

```text
  dense to hybrid   better  3  worse 10  same 23  MRR -0.07  p = 0.037
  dense to rerank   better  2  worse  6  same 28  MRR +0.00  p = 1.000
```

For a paraphrase, BM25 matches the product name and little else, so it votes for the wrong passages with the same weight as the vectors' good ones. The reranker repairs the codes. Its average then equals plain vectors, yet eight individual queries moved. Which system is better depends on whether technicians or customers matter more to you, and no average can answer that.

Treat p = 0.037 with care. The demo makes four comparisons on 36 queries, so one small p-value by luck wouldn't be shocking.

Go further into each part:

```bash
uv run python -m w06_hybrid_search search "Breeze energy saving on a port" --method bm25 --bare
uv run python -m w06_hybrid_search compare dense hybrid --k 1
uv run python -m w06_hybrid_search pipeline --parallel 3 --per-second 10
uv run python -m w06_hybrid_search timing --repeats 20
```

`timing` reports the median and p95 on your machine, for a tiny in-memory index with no network. Use it to compare the stages with each other and not to predict a real system.

## Your tasks

### 1. Give the lists different weights

`reciprocal_rank_fusion` accepts weights that the engine doesn't use. Add a `--dense-weight` option to `compare`. Predict the weight at which hybrid stops losing to dense, then measure 1, 2, 3 and 5.

**Done when:** you have a table of better, worse and MRR for each weight, and can say what happened to the code queries as the weight grew.

### 2. Route by query type

Send queries that contain an error code to BM25 and the rest to vectors. Predict the MRR before you run it.

**Done when:** `route` works as a method in the demo, a paired comparison with `dense` and `rerank` is printed, and a test covers a query with both a code and a description.

### 3. Raise the ceiling

Find which of the reranker's failures were never in its 20 candidates. Change `depth` to 5, 10, 40 and 80 and measure again.

**Done when:** each remaining failure is labelled "never retrieved" or "retrieved but ranked low", and you can say which kind a better reranker could fix.

### 4. Write ten harder queries

Add ten queries in the words of someone who has never read the library. Write all ten before running any of them.

**Done when:** they're in `queries.json` with correct labels, the scores are updated, and you've noted whether your choice of best method changed.

### 5. Find the fastest safe pipeline

The service allows 3 calls at once and 5 a second, and each call takes half a second. Work out on paper the shortest possible time for 18 batches. Then search for client settings that reach it with nothing refused.

**Done when:** your measured time matches your calculation to within a tenth of a second, and you can say which of the two limits is the bottleneck. Repeat for a service that takes 1 second per call.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Hybrid buries an exact match | Part 3 of the demo | A per-query list of what got worse |
| The average hides a trade between groups | Run `compare` on `dense` and `rerank` | MRR by kind of query, and better and worse counts |
| Identical passages from different products | Search with `--bare` | Context added before indexing |
| The reranker is blamed for a retrieval miss | `test_reranker_only_reorders_what_was_retrieved` | Check candidate recall separately |
| The right passage doesn't fit the prompt | Part 5: the right passage is inside 67% of prompts at 60 tokens and 83% at 240 | Measure what's in the packed text |
| Retries hide a client that is too fast | `pipeline --per-second 10` finishes with 9 refused calls | Count refusals, even when the job succeeds |
| Reranker trained on the test queries | Remove the filter in `training_queries` | A test checks that no document is in both sets |

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-06` runs the tests, every command above and the comparison with the saved output. If you changed the demo on purpose, add `--update` and review the difference.

## Stretch challenges

- Grade relevance from 0 to 3, since the "fix" passage is still useful when the label says "symptom", and compute nDCG.
- Expand queries with synonyms before BM25 and compare that with adding vectors.
- Cache query vectors and rerun `timing`. Which stage dominates now?
- Give tokens to the pacer by text length, for a service that limits tokens per minute as well as calls.

## Optional integrations

Swap `Embedder` for a trained embedding model, or the linear reranker for a cross-encoder such as those in Sentence Transformers. Both can run locally for free after a download, and nothing leaves your machine. Hosted versions charge for the text you send. The embedding cost comes once per chunk, and the reranking cost comes on every query. They also receive your library and your users' questions, so check that's allowed. Then run the same 36 queries. The harness is the part worth keeping.

## References

- [Reciprocal Rank Fusion](https://dl.acm.org/doi/10.1145/1571941.1572114) by Cormack, Clarke and Büttcher, the paper that introduced the method
- [Contextual retrieval](https://www.anthropic.com/news/contextual-retrieval), which describes adding generated context to chunks
- [Okapi BM25](https://en.wikipedia.org/wiki/Okapi_BM25) and [latent semantic analysis](https://en.wikipedia.org/wiki/Latent_semantic_analysis), short introductions to the two retrieval methods
- [Sentence Transformers: retrieve and re-rank](https://sbert.net/examples/sentence_transformer/applications/retrieve_rerank/README.html)
- [Python synchronization primitives](https://docs.python.org/3/library/asyncio-sync.html) for `asyncio.Semaphore`
- AIMLJourney: [hybrid search and rank fusion](https://aimljourney.com/read/w06-hybrid-search-and-rrf) and [comparing retrieval changes](https://aimljourney.com/read/w06-comparing-retrieval-changes)
