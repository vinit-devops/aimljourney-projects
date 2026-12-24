# Week 5: Build document search that survives a crash

**Level:** intermediate · **Time:** 7 to 10 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

An invented software company hosts policy documents for three customers: Acorn, Birchwood and Cobalt. Staff ask "how quickly must I report a stolen laptop?" and expect the right paragraph from their own company's rules.

The first version was a script. When it crashed halfway through a file, the search returned the first two paragraphs of a document whose third paragraph held the exception. Running it again stored everything twice. And one search across all customers, filtered afterwards, often came back empty.

You'll build the ingestion service and the search underneath it. A document is stored completely or not at all, running it twice changes nothing, and each customer sees only their own files.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Typed ingestion | Tell new, changed, copied and invalid documents apart | `ingest.py` |
| Async transactions | Keep the database whole when a write fails or the process dies | `ingest.py`, `database.py` |
| Schema migration | Change a column's type forward and back with data in it | `database.py` |
| Chunking | Compare three ways to cut a document on labelled questions | `chunking.py` |
| Vector search | Rank by similarity and know what the vectors can't see | `embed.py`, `search.py` |
| Graph index | Build a small HNSW index and find out why it misses results | `graph.py` |

A chunk is a piece of a document small enough to search and quote. Start with `corpus.py` and `ingest.py`, then `database.py`. Leave `graph.py` for last.

## Architecture

```mermaid
flowchart LR
  raw[document] --> contract{DocumentIn<br>contract}
  contract -- invalid --> rejected[rejected, with a reason]
  contract --> cut[chunking.py<br>embed.py]
  cut --> tx
  subgraph tx[one write transaction]
    check[seen before?] --> doc[(documents)]
    doc --> chunks[(chunks and vectors)]
  end
  chunks --> filter[SQL filter<br>tenant, department, year]
  filter --> exact[exact search]
  filter --> graph[graph.py<br>HNSW-style index]
```

SQLite, the transactions and the killed process are real. Accuracy, recall and comparison counts are measured on 312 generated documents. The embeddings are hashed from words and letter groups with no trained model behind them, so they stand in for the mechanics and not for the quality of a real embedding model.

## Design decisions and trade-offs

**Embed first, then open the transaction.** SQLite allows one writer at a time. With a real embedding service, holding the write lock during a network call would stop everyone else. The cost is wasted work when a document turns out to be a duplicate.

**Let the database have the last word on duplicates.** The code checks first, because that gives a helpful message. The unique constraints catch whatever the check misses.

**Look for duplicates only inside the tenant.** Saying "we already have this file" across tenants would reveal another customer's documents. Storing the same text twice is the price.

**Filter before ranking.** The demo's last part searches everyone's documents and then filters. None of the ten results survive. Filtering in SQL first gives ten.

**Exact search is the default.** Comparing a query with every vector is simple, always right and fast at this size. An index earns its place when exact search is measurably too slow. In plain Python the graph isn't faster here, even though it does less work. Run `timing` to see.

**Migrations by hand.** Each one is a pair of functions and a version number stored by SQLite. Alembic does the same for real projects, with generated scripts, branches and support for many databases.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-05-tenant-document-search
```

## Run it

```bash
uv run python -m w05_doc_search demo
```

The full output is in [expected/demo.txt](expected/demo.txt). Two parts deserve a closer look. First, chunking:

```text
                chunks  direct questions  paraphrases
  fixed          1,248               92%          17%
  sentences      1,242               96%          12%
  sections       1,248               96%          12%
```

A direct question uses the document's own words. A paraphrase such as "I am having a baby, how long can I be off work?" doesn't, and the search nearly always fails. No chunking strategy fixes that. Hashed vectors match spelling, and meaning needs a trained model.

Second, the graph index:

```text
  top 10                                      recall  comparisons
  exact, distinct vectors                     100.0%          514
  graph, width 10                              82.3%           82
  graph, width 40                              98.1%          192
  graph, width 80, only nearest links          54.2%          155
  graph, width 80, copies left in              64.4%          171
```

Recall is the share of the true ten nearest vectors that the index found. The width is how many candidates it keeps in hand while walking. The last two rows are mistakes worth making once. If each node links only to its nearest neighbours, groups of similar paragraphs become islands. If dozens of identical paragraphs are indexed separately, they link to each other and do the same. More width doesn't help, because you can't walk to an island.

Now try the pieces:

```bash
uv run python -m w05_doc_search search "report a stolen laptop in Ghent" --tenant birchwood
uv run python -m w05_doc_search recall --widths 10,20,40,80,160
uv run python -m w05_doc_search crash
uv run python -m w05_doc_search timing --widths 10,40
```

`crash` starts a second Python process and ends it with `os._exit` between two chunks. That skips every cleanup step, the way a killed container does. Then it reopens the file and checks what's there.

## Your tasks

### 1. Tune the walk

Predict the smallest `--widths` value that reaches 95% recall. Find it with `recall`. Then change `links` in `Graph` from 8 to 4 and 16 and find it again each time.

**Done when:** you have a table with recall and comparisons for three link counts, and can say which setting reaches 95% with the least work.

### 2. Catch near-copies

The demo adds one line to a copied document and the service stores it as new. Compare the word sets of a new document with the tenant's existing ones and report `near-duplicate` when they overlap by more than a limit you choose.

**Done when:** the edited copy is reported, all 312 original documents are still stored, and you can explain how you chose the limit. The corpus makes this harder than it sounds.

### 3. Write migration 3

Add a `heading` column to `chunks`, filled from the text already stored. Write the way back as well, and use the new column in `Hit`.

**Done when:** a test goes from version 3 to 2 and back with 20 documents in the database, every chunk is unchanged, and a failure halfway leaves version 2 intact.

### 4. Put the title in every chunk

Search results from the "Good to know" section don't say which site they belong to. Prefix each chunk's text with the document title before embedding it, while storing the original text. Predict the effect on both question types.

**Done when:** you have before and after numbers for all three strategies and a sentence explaining the change in the number of distinct vectors.

### 5. Index each tenant separately

Build one graph per tenant and compare its recall and comparisons with one shared graph filtered afterwards.

**Done when:** you can show both numbers for the filter query in the demo, and say when hundreds of small indexes would become a problem of their own.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Half a document is searchable | `crash`, or raise an error in `before_chunk` | One transaction around the document and its chunks |
| A failed migration leaves a mixed table | `test_failed_migration_rolls_back_the_table_change` | `BEGIN` is issued explicitly, so table changes roll back too |
| New code runs on an old database | Migrate to version 1 and ingest | The service checks the version on its first write |
| Two writers store the same file | `test_two_writers_racing_on_one_file_store_it_once` | The write lock is taken before the check |
| Filtering after search returns nothing | Part 6 of the demo | Filters go into the SQL query |
| The index quietly misses results | The last two rows above | Measure recall against exact search on your own queries |
| The in-memory snapshot is out of date | Ingest after loading a `Snapshot` and search again | Nothing here. Reload it, and decide how stale is acceptable |

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-05` runs the tests, every command above and the comparison with the saved output. If you changed the demo on purpose, add `--update` and review the difference.

## Stretch challenges

- Add deletion to the graph. Marking a node as deleted is easy, so measure what happens to recall once half are marked.
- Store the graph's links in SQLite and load them, instead of rebuilding on every start.
- Kill the process at every possible chunk, in a loop, and check the database each time.
- Add a `status` table that records rejected documents, without storing the rejected text.

## Optional integrations

**PostgreSQL with pgvector.** It gives you HNSW indexes, filters and transactions in one database. A local container is free and keeps documents on your machine. A managed instance is billed while it runs, whether or not you use it. The migration and the `BEGIN` handling here are specific to SQLite, so you'd use Alembic there.

**A trained embedding model.** Replace `embed` and set `DIMENSIONS` to match, then run the paraphrase questions again. A local model is free after the download. A hosted one charges for every token you index and receives the text of every document, so check that your customers' contracts allow it.

## References

- [Efficient and robust approximate nearest neighbor search using HNSW graphs](https://arxiv.org/abs/1603.09320), the paper behind `graph.py`
- [SQLAlchemy asyncio](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html) and its [SQLite notes](https://docs.sqlalchemy.org/en/20/dialects/sqlite.html) on transactions
- [SQLite: transactions](https://www.sqlite.org/lang_transaction.html) for `BEGIN IMMEDIATE`
- [pgvector](https://github.com/pgvector/pgvector) and [Alembic](https://alembic.sqlalchemy.org/) for the production versions
- AIMLJourney: [the HNSW index](https://aimljourney.com/read/w05-hnsw-index) and [async transactions with SQLAlchemy](https://aimljourney.com/read/w05-sqlalchemy-async-transactions)
