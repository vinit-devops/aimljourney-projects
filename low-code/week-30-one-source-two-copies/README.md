# Keep one source and two copies in step

**Week 30: Data architecture and enterprise retrieval**

## The problem

A support team keeps its documents in Postgres. The assistant also needs a search index and a vector store. After a year the three disagree: the assistant quotes a deleted letter, one index has no tenant field, and nobody dares to rebuild it. Then a customer asks to be forgotten.

A good result has one source and copies that you can throw away. Every change and every deletion reaches every copy, and you can prove it.

## What you will learn

- Write a change and its log entry in one transaction.
- Apply changes so that repeats and late arrivals do no harm.
- Rebuild a copy next to the live one and compare the two.
- Rename a column in steps while two versions of an application run.
- Erase a person from the copies and from the log that feeds them.

## Architecture

```mermaid
flowchart LR
  A[Applications] --> P[(Postgres:<br/>documents)]
  P -- same transaction --> L[(Change log)]
  L --> N{Deleted?}
  N -- no --> W[Write to both]
  N -- yes --> D[Delete from both]
  W & D --> S[(Search index)] & V[(Vector store)]
  L --> R[Rebuild next to<br/>the live copies]
  P & S & V & R --> C{All the same?}
```

n8n moves the changes. Postgres is the only place where anybody writes.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| One source and copies | The application writes to all three stores | Never. The second write can fail after the first one worked. |
| Rebuild next to the live copy | Rebuild in place | The copy is small and nobody uses it at night. |
| Blank the personal data in the log | Delete the log rows | No copy still needs to learn about the deletion. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [PostgreSQL](https://www.postgresql.org/docs/17/) | 17.12 | PostgreSQL License | The source and its change log |
| [OpenSearch](https://docs.opensearch.org/latest/) | 3.10.1 | Apache-2.0 | The search copy |
| [Qdrant](https://qdrant.tech/documentation/) | 1.20.4 | Apache-2.0 | The vector copy |
| [n8n](https://docs.n8n.io/) | 3.7.6 | Sustainable Use License: source-available, free for internal use, not open source | Applying, rebuilding and reading back |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | The comparison |

## Set up

You need Docker with Compose v2 and about 3 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-30             # shows what would be downloaded
sh low-code/lab.sh setup week-30 --download  # downloads it, at most 1430 MB
```

Images you already have from another lab are not downloaded again.

## Run it

```sh
sh low-code/lab.sh check week-30
```

The run takes about a minute, because OpenSearch is slow to start. In that time:

1. Postgres gets 24 documents. One is changed and one is deleted.
2. The apply flow copies them into the search index and the vector store.
3. A column is renamed, two versions of the application each add a document, and customer C3 is erased.
4. The apply flow runs again. A second flow builds both copies from nothing under a new name.
5. The last flow reads all four copies back, and a query compares them with Postgres.

`expected/copies_overview.csv` should show the same line five times: 21 documents, 9 for acme, 12 for bolt, and 5 on the gold plan. `expected/differences.csv` should have only its header.

The last flow also sends an old change for document 3, which belonged to C3. OpenSearch answers 409 (`expected/old_change.csv`), because it has seen a newer change number.

Then open the flow and follow the data through it:

```sh
sh low-code/lab.sh open week-30
```

Go to <http://localhost:5678>, create the local owner account with a made-up email, and open **Week 30: apply changes to both copies**. `open` prepares the first file of changes, so you can execute this flow here. Use `lab.sh run` for the whole lab with the rename, the erasure and the checks.

To keep an edited workflow, use **Download** in the n8n menu and save it over the file in `workflow/`. Then run `sh low-code/lab.sh run week-30`.

| File | What it is |
| --- | --- |
| `workflow/apply-changes.json` | Applies the newest change of each document to both live copies |
| `workflow/rebuild-copies.json` | Builds both copies again under a new name |
| `workflow/read-copies.json` | Reads all four copies back |
| `db/1-schema.sql` | Tables, change log and 24 documents |
| `db/2-rename.sql` | The rename in three steps |
| `db/3-erase.sql` | The erasure |
| `sql/compare.sql` | The comparison and checks |
| `expected/` | The results you should get |

## Experiments

Edit the files in `low-code/week-30-one-source-two-copies/`, then use `sh low-code/lab.sh run week-30` to see the new results. `git checkout low-code/week-30-one-source-two-copies` puts the originals back.

### 1. Forget a second customer

C5 has four documents and wants to be erased too. Predict the new totals for acme, bolt and gold. Then change both conditions in `db/3-erase.sql`, for example to `customer = 'C3'` or `'C5'` with `IN`, and run the lab.

**Done when:** every line of `copies_overview.csv` shows 17 documents, and `differences.csv` is still empty.

### 2. Skip a step of the rename

Delete the `UPDATE` under "Step 2, fill the old rows" in `db/2-rename.sql`. The SQL still runs without an error.

**Done when:** you can say which data was lost for good in Postgres, why the copies still have it, and why you would keep the old column for a week before you drop it.

### 3. Let old news win

In `workflow/read-copies.json`, open **Send an old change again** and remove `&version=1&version_type=external` from the URL. The store now accepts whatever comes last.

**Done when:** document 3 of the erased customer is back in the search index, and you can explain how a queue that delivers messages twice could cause this in real life.

### 4. Read as one tenant

In both nodes named **All in vectors**, add `filter: { must: [{ key: 'tenant', match: { value: 'acme' } }] }` after `with_payload: true`. Predict how many documents come back.

**Done when:** you see 9 documents, all from acme, and you can explain what the same filter would return from a copy that was rebuilt without the tenant field.

## Failure modes

Each fault replaces prepared files. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-30 vectors-never-forget
sh low-code/lab.sh break week-30 rebuild-loses-the-tenant
sh low-code/lab.sh break week-30 the-log-remembers
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `vectors-never-forget` | In the flow, deletions go to the search index only. | The comparison with the source and the search for the erased customer. |
| `rebuild-loses-the-tenant` | Somebody simplified the rebuild flow and left out the tenant field. A filter on the tenant would now find nothing, or a missing filter would show everything. | The field-by-field comparison. Counting documents would show no difference. |
| `the-log-remembers` | The customer is gone from all copies, but the log still has the old titles. | The query that looks for the customer in the log itself. |

## Verify your work

- `sh low-code/lab.sh check week-30` ends with "all checks passed".
- You can explain why the application never writes to the search index itself.
- You can list every place where data about C3 existed, including backups, which this lab does not have.
- You can say in which of the three steps of the rename you could still go back.

## What is real and what is simulated

**Real:** Postgres with its triggers and transactions, OpenSearch, Qdrant, the three n8n flows, the rename and the erasure.

**Simulated:** the documents, the customers and the vectors, which are three hand-written numbers each.

The flow applies changes when you run it. A real one runs all the time and needs an alarm for changes that wait too long. Real stores also keep deleted data in files and backups for a while, so read what your provider promises before you promise it to a customer.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All data is made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-30
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

## References

- [PostgreSQL: trigger functions](https://www.postgresql.org/docs/17/plpgsql-trigger.html)
- [OpenSearch: index document API](https://docs.opensearch.org/latest/api-reference/document-apis/index-document/)
- [Qdrant: points](https://qdrant.tech/documentation/concepts/points/)
- [n8n: HTTP Request node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.httprequest/)
