# Reference design: catalogue search

One possible answer to the question "Design search for a course catalogue." Write your own before you read it.

## Scope and numbers

Example numbers for an invented company: 2 million items, 300 searches a second at peak, 50,000 item changes a day. A result page should appear within 300 ms at p95. Changes should be searchable within five minutes, removals within one.

Out of scope: spelling correction, advertising, languages other than English.

## Request path

```mermaid
flowchart LR
  user[Search box] --> api[Search API]
  api --> words[Word index<br>BM25, top 200]
  api --> meaning[Vector index<br>IVF or HNSW, top 200]
  words --> merge[Merge and remove duplicates]
  meaning --> merge
  merge --> rank[Learned ranker<br>up to 400 candidates]
  rank --> rules[Rules<br>availability, variety]
  rules --> user
```

| Step | Example budget | If it fails |
| --- | --- | --- |
| Understand the query, check permissions | 20 ms | Refuse. Never search without the permission filter |
| Both indexes, in parallel | 80 ms | Continue with the one that answered |
| Fetch features | 40 ms | Use defaults and record that you did |
| Rank up to 400 candidates | 40 ms | Show the merged order |
| Rules and response | 20 ms | |

The steps add up to 200 ms. The other 100 ms is room for the network and for slow days.

## Index path

Item changes go through a queue to an indexing worker, which writes to both indexes with the item's version number. An older version never replaces a newer one. A removal is written to a small deny list that the API checks, so it works before the indexes catch up. A new embedding model gets a new index next to the old one. Switch over after comparing them on the same queries, and keep the old index for a week.

## Size and shards

Two million vectors of 384 numbers at 4 bytes each take about 3 GB, plus the index structure. That fits on one machine, so begin with one shard and two replicas. Split when memory or rebuild time forces you to. A query must ask every shard and wait for the slowest. If one shard answers slowly 1% of the time, ten shards make about 10% of the queries slow.

## How we know it works

- **Offline:** Recall@200 for the candidates, NDCG@10 for the final order, on held-out queries, split into frequent, rare and new.
- **Online:** an experiment on searches that lead to an enrolment, with latency and empty result pages as limits.
- **Every day:** share of searches with a missing feature, index age, results per source.

## What we decided against

- **Vectors only.** Course codes and names need exact matches.
- **A large model that reads all 400 candidates.** It costs more and breaks the time budget. It could re-order the first 20 later, if an experiment shows a gain.
- **Learning from raw clicks.** They mostly teach the ranker what was at the top before.
