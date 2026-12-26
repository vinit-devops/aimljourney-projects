# Load a vector database that survives a crash

**Week 5: Vector retrieval and ingestion**

## The problem

Three companies share a document search. Every night a job loads their documents into a vector database. One night the machine restarted half way through. The job ran again, and since then some documents show up twice. Nobody dares to change the embedding model, because that would mean loading everything again.

A good result is a load you can repeat at any point, a search that never crosses from one company to another, and a new version you can switch to and back from in one step.

## What you will learn

- Choose point ids so that repeating work changes nothing.
- Kill the job and the database, and prove what survived.
- Filter by tenant inside the search instead of afterwards.
- Compare an approximate index with an exact search.
- Build a new version next to the old one and move a name between them.

## Architecture

```mermaid
flowchart LR
  S[3,003 source rows] --> C[Clean and embed<br/>in SQL]
  C -->|3 rejected,<br/>with a reason| R[Rejects]
  C --> B[10 batches for<br/>each version]
  B --> N[n8n: one batch<br/>at a time]
  N -->|ids from names| V1[(docs_v1)]
  N --> V2[(docs_v2)]
  A([alias: docs]) -.now.-> V1
  A -.after the switch.-> V2
  Q[Searches] --> A
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Id from the document name | A random id | Every row is a new event and repeats are impossible. |
| Start from the first batch after a crash | Remember the last batch | Loading takes hours. Then store the position, and keep the stable ids anyway. |
| New collection plus alias | Change vectors in place | Never when the vector length changes. Old and new vectors can't be compared. |
| Exact search as the referee | Trust the index | You have no labelled answers and need a first quality number. |

Storing a batch twice is safe here because the second write replaces the same points. That isn't a transaction: in the middle of a load, a search can see half of the new documents.

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [n8n](https://docs.n8n.io/) | 3.7.6 | Sustainable Use License: source-available, free for internal use, not open source | Loading, switching, searching |
| [Qdrant](https://qdrant.tech/documentation/) | 1.20.4 | Apache-2.0 | The vector database |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Cleaning, vectors, brute-force search, checks |

## Set up

You need Docker with Compose v2, 2 GB of free disk and 3 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-05-crash             # shows what would be downloaded
sh low-code/lab.sh setup week-05-crash --download  # downloads it, about 500 MB in all
```

## Run it

```sh
sh low-code/lab.sh check week-05-crash
```

`steps.txt` shows the order of events. The result is in `expected/timeline.csv`:

| Step | Points in the database | What happened |
| --- | --- | --- |
| before ingest | 0 | First run starts, and stops itself after batch 4 |
| before ingest | 1,200 | The database was killed and started again. The four finished batches are still there. |
| after ingest | 3,000 | The second run started from batch 1 and ended with no duplicates |
| searched docs_v1 | | Searches use version 1 |
| after migration | 3,000 | Version 2 is complete, so the alias moved |
| searched docs_v2 | | The same searches now use version 2 |
| searched docs_v1 | | One request rolled it back |

`recall_on_this_computer.csv` in the scratch folder compares the graph index with the exact search. The graph is built with some randomness, so your numbers will differ a little. When this lab was tested, a wide search found all the best results and a narrow one missed about 3 in 100.

To see the flows, use `sh low-code/lab.sh open week-05-crash` and go to <http://localhost:5678>. `open` prepares the source files. The first flow stops part way on purpose, so use `run` to execute the whole lab and the editor to read and change the flows.

| File | What it is |
| --- | --- |
| `workflow/` | Four n8n flows: ingest, search, migrate, roll back |
| `sql/prepare.sql` | Cleaning, ids, vectors and batches |
| `sql/report.sql` | Brute-force search, recall and the checks |
| `fixtures/` | Word lists, searches, three bad rows and the crash setting |

## Experiments

Change a file, then use `sh low-code/lab.sh run week-05-crash`. Results are in `low-code/.lab/week-05-crash-safe-vector-ingest/out/`.

### 1. Move the crash

In `fixtures/settings.csv`, let the first run stop after batch 7. Predict the second line of the timeline before you run it.

**Done when:** you predicted 2,100, check 2 fails because it expects the original crash, and check 3 still passes. Explain why check 3 doesn't care where the crash was.

### 2. Filter too late

Look at `hits_docs_v1.csv`. For search `q02`, take the ten documents of the `exact` row and look up their tenants in `vectors.csv`. Count how many belong to the tenant who asked.

**Done when:** you have found two of ten, and can explain why a search that filters afterwards shows almost empty pages, and why its result count tells the tenant something it shouldn't.

### 3. Lose a batch during the migration

In `workflow/3-migrate.json`, change the filter **Batches for docs_v2** so that it also requires `Number($json.batch) < 10`.

**Done when:** the timeline shows "migration refused" with 2,700 points, and searches still use version 1. Say what a count can't detect, and what you would compare as well.

### 4. Trade memory for quality

In `1-ingest.json`, change `m` from 8 to 4 in **Create docs_v1**. In `2-search.json`, change the narrow search from 10 to 40. Run each change three times.

**Done when:** you have a small table of settings and recall, and one sentence on why three runs are the minimum. On 3,000 documents an exact search is fast enough. Name the size at which you would test again.

## Failure modes

```sh
sh low-code/lab.sh break week-05-crash
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `random-ids` | The second run adds 3,000 new points to the 1,200 old ones | The count is 4,200. The migration also refuses to switch, because the two versions disagree. |
| `tenant-filter-missing` | Tenant searches return everybody's documents | Every hit is checked for its tenant. The searches themselves look perfectly healthy. |

## Verify your work

- `sh low-code/lab.sh check week-05-crash` ends with "all checks passed".
- You can say what happens if the crash comes after Qdrant stored a batch but before n8n heard the answer.
- You have a written rule for when the alias may move.

## What is real and what is simulated

**Real:** the writes, the killed database process, the restart from its own storage, the index, the filters, the alias switch and every search.

**Simulated:** the documents, and the meaning in the vectors. Each word gets a fixed random direction, so texts match when they share words, not when they mean the same thing. The kill tests a crashed process. It doesn't test a lost disk, a power failure or a cluster.

## Cost, data and cleanup

The lab runs on your machine, needs no account and has no internet access. All documents are made up.

```sh
sh low-code/lab.sh stop week-05-crash
```

This deletes the database too. Back up a real one with snapshots before you try any of this on it.

## References

- [Qdrant: points and ids](https://qdrant.tech/documentation/concepts/points/)
- [Qdrant: collection aliases](https://qdrant.tech/documentation/concepts/collections/)
- [Qdrant: indexing and HNSW](https://qdrant.tech/documentation/concepts/indexing/)
- [Qdrant: filtering](https://qdrant.tech/documentation/concepts/filtering/)
- [n8n: Loop Over Items](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.splitinbatches/)
