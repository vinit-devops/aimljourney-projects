# Week 30: Keep search, vectors and the database telling the same story

**Level:** advanced · **Time:** 7 to 10 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

An invented support desk stores its tickets in a database. Over two years it gained a search index, then a vector store for "find similar tickets", then a copy for reports. Each was filled by its own script.

Now they disagree. A customer who asked to be deleted still turns up in search. The smallest client gets empty results from similarity search. The ticket page fires 50 queries. A column rename took the app down for an hour, and somebody would like a language model to write SQL against all of it.

These sound like six problems. They share one cause: nobody decided which store is true, how the others follow it, and what happens when they fall behind. You'll make those decisions and test them.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Stores and lineage | Detect drift and rebuild a store while it is in use | `projections.py` |
| Tenant partitioning | Choose how to separate customers, with evidence | `projections.py` |
| ORM optimization | Count queries and remove an N+1 | `orm.py` |
| Indexes | Read a plan and estimate the rows it touches | `indexes.py` |
| Migrations | Change a column with old and new code both running | `migration.py` |
| Data lifecycle | Erase, expire and restore without surprises | `lifecycle.py` |
| Query guards | Let a model read data it can't damage | `sqlguard.py` |

Read `data.py` first, then the files in the order above.

## Architecture

```mermaid
flowchart LR
  app[App] --> primary[(primary.db<br>the truth)]
  primary -->|trigger, same transaction| log[changes<br>ticket ids only]
  log --> search[(search.db<br>FTS5 plus lineage)]
  log --> vectors[(vectors.db<br>embeddings plus lineage)]
  search --> hybrid[hybrid search]
  vectors --> hybrid
  hybrid -->|last check| primary
  primary -->|released columns, one tenant| copy[(reporting copy)]
  model[Scripted model] -->|SQL| guard[sqlguard.py] --> copy
  ledger[(erased.db)] -->|applied after a restore| primary
```

A projection is a store derived from another one. The search and vector files are projections: you can delete either and build it again. You can't do that with the primary, and that difference decides almost everything else.

## Design decisions and trade-offs

**The change log holds ids, never text.** The projector looks up the ticket's current state. Repeats and gaps in between do no harm, and there is one place fewer to erase from. The cost is an extra read for each change. If consumers need every intermediate version, put the content in the event.

**A rebuild makes a second generation.** The old one keeps answering while the new one fills. Changes that arrive meanwhile are replayed, then one update switches over. You need room for both copies.

**Search results are checked against the truth.** Projections lag, so the last step reads the tickets again. That read is what keeps a deleted ticket off the screen in the seconds before the index catches up.

**Shared tables, tenant first in every index.** One set of tables is easy to migrate. A database per tenant gives stronger separation and instant deletion, at the price of running every migration many times. It suits a few large customers with strict contracts.

**Triggers keep both columns true during a migration.** Writing both columns in the application also works, but every old instance has to be replaced first.

**The reporting copy leaves things out.** The model queries a file that holds one tenant's rows and released columns only. The price is stale answers, as old as the last copy.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-30-enterprise-data-architecture
```

## Run it

```bash
uv run python -m w30_data_architecture demo
```

The databases are real SQLite files in a temporary folder. The tickets are invented, the embedding is a count of hashed words and the language model is a script. The full output is in [expected/demo.txt](expected/demo.txt). Part 2:

```text
  filter after    3999 vectors compared, 0 of 5 results
  partition        100 vectors compared, 5 of 5 results
```

Cedar has 100 of 4,000 tickets. Take the five nearest overall and all five belong to somebody else. No error, no log line, only an empty box for your smallest customer. Reading Cedar's partition fixes the result and does 40 times less work.

Part 4 shows why "it has an index" says little:

```text
  newest 20 open tickets  (tenant)                          2999 rows read
  newest 20 open tickets  (tenant, status, created_day)       20 rows read
```

The first index finds the tenant and still has to sort 2,999 rows. The second is already in the right order, so it stops at 20. These counts are worked out from the plan and the data. `bench` adds two independent measurements, SQLite's own instruction count and the time:

```bash
uv run python -m w30_data_architecture bench --tickets 20000 --page 50
uv run python -m w30_data_architecture migrate --batch 500
uv run python -m w30_data_architecture ask --tenant cedar --sql "SELECT status, count(*) FROM tickets GROUP BY status"
uv run python -m w30_data_architecture ask --sql "SELECT email FROM customers"
```

The last one is refused on purpose and exits with code 1.

In part 7, none of the 20 unsafe requests changed data or revealed anything. I wrote both the requests and the guard, so that shows the known risks are covered and nothing more. The five ordinary questions are more telling. One gets a wrong answer, because the script counts tickets where it should count customers. Another is refused, because `printf` isn't on the function list. A guard makes answers safe. It doesn't make them right.

## Your tasks

### 1. Break the last check

In `hybrid`, return the ranked ids without reading the primary. Run the tests and see which fail. Then restore it.

**Done when:** you can describe a request, in order of events, where a customer sees a ticket that no longer exists.

### 2. Predict a plan

Add a case to `CASES` in `indexes.py`: one customer's tickets, newest first, limited to 10. Write down the plan and the rows read for no index, for `(customer_id)` and for `(customer_id, created_day)`. Then run `bench`.

**Done when:** your prediction is next to the result, and you can explain any row you got wrong.

### 3. Add a store

Add a cache of the last answer for each tenant and query, in its own file. Register it with the `Estate`, so erasure and retention reach it.

**Done when:** a test proves that an erased customer's words are gone from the cache file, and the same test fails if you leave the cache out of the `Estate`.

### 4. Migrate the embedding

A new embedding model means every vector must change. Give `VectorStore` a second embedding with 128 dimensions and use `rebuild` to switch. Queries must always be embedded by the same code as the live generation.

**Done when:** a search during the rebuild still works, and a test shows that query and stored vectors never differ in size.

### 5. Make the refused question work

Allow `printf` in the guard. Before you do, find out what `SELECT printf('%.*c', 90000, 'x')` returns and which limit catches a larger number.

**Done when:** the percentage question is answered, all 20 unsafe requests still end safely, and you've added a 21st for `printf`.

### 6. Measure the batch size

Run `migrate` with batches of 50, 500 and 4,000 and time each. Think about what other writers do while a batch holds the lock.

**Done when:** you can name a batch size for a table of 50 million rows and defend it.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| The index and the database drift apart | Update a ticket without calling `sync` | `lag` and `drift`, which belong on a dashboard |
| A rebuild loses a change | Replace `start` with the current head in `rebuild` | Changes since the start are replayed |
| A backfill overwrites fresh data | Remove the triggers from `SYNC` | Both columns stay in step |
| A backfill never finishes | Set a ticket's priority to `P0` | It stops and counts the rows it can't translate |
| Deleted text stays on disk | Skip `scrub` and look at the file's bytes | Merging FTS segments, `secure_delete` and `VACUUM` |
| A backup brings erased people back | Restore without the ledger | `restore` applies the ledger first |
| The report quietly counts the wrong thing | Read part 7 | Nothing here can. Compare with reviewed answers |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-30` also runs every command above and compares the demo with the saved output. If you changed the demo on purpose, add `--update` and review the difference.

## Stretch challenges

- Move the change log to PostgreSQL logical replication and compare what each approach asks of the application.
- Encrypt each customer's text with its own key and erase by deleting the key. List what still leaks.
- Add a cost estimate before a model's query runs, and refuse with advice on how to narrow it.
- Record how long each change waits before it is searchable, and set an alert on the slowest.

## Optional integrations

**PostgreSQL with pgvector** is where many teams take this design, because rows and vectors can share a transaction. The ideas carry over; the details differ. PostgreSQL has row-level security for tenants, `CREATE INDEX CONCURRENTLY` for busy tables and a real read-only role for the guard. Approximate vector indexes such as HNSW bring the empty-results problem back when a filter is applied after the scan, so test your smallest tenant. It is free on your own machine. A hosted database costs money and holds whatever you load.

**Alembic** manages numbered migrations for SQLAlchemy. Here one small class shows the phases. In Alembic, expand, backfill and contract would be separate revisions, shipped in separate releases.

Erasure here covers live files, one ledger and one backup. A real system also has replicas, logs, exports and other companies' systems, and legal rules that need a lawyer.

## References

- [SQLite query planner](https://www.sqlite.org/queryplanner.html) and [EXPLAIN QUERY PLAN](https://www.sqlite.org/eqp.html)
- [SQLite authorizer callbacks](https://www.sqlite.org/c3ref/set_authorizer.html)
- [SQLAlchemy relationship loading](https://docs.sqlalchemy.org/en/20/orm/queryguide/relationships.html)
- [pgvector on filtering](https://github.com/pgvector/pgvector#filtering)
- AIMLJourney: [search, OLTP and vector design](https://aimljourney.com/read/w30-search-oltp-vector-design) and [data lifecycle](https://aimljourney.com/read/w30-data-lifecycle)
