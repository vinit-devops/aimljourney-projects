# Week 7: Build a knowledge base that can't leak across tenants

**Level:** advanced · **Time:** 6 to 9 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A company sells an internal help assistant to other businesses. Acorn Bikes and Brindle Bank are two of its customers, or tenants. Their documents share one search index because running one per customer costs too much.

Last month a developer added a "related documents" query and forgot `WHERE tenant = ?`. For an hour, bank staff could see bike company documents. The week before, an engineer who'd changed teams could still search their old team's files, because the index refreshed overnight. Then the legal team asked for proof that a deleted document was really gone, and nobody could give it.

A good result is a system where forgetting the filter gives an error instead of a leak, a revoked right stops working on the next request, and deletion is something you can check.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Tenant, user and agent authority | Work out effective rights as an intersection | `source.py`, `authorize` |
| Database boundary | Refuse any query that goes around the policy | `boundary.py` |
| Access checks before ranking | Filter first, then score with visible rows only | `repository.py` |
| Refresh and deletion | Send changes through an outbox to every copy | `index.py` |
| Freshness | Withhold a result that changed after indexing | `repository.py`, `_still_current` |
| Side channels | Measure what counts and scores give away | `naive.py`, `experiments.py` |

Read the files in this order: `contracts.py`, `source.py`, `index.py`, `boundary.py`, `repository.py`, `naive.py`, `experiments.py`.

## Architecture

```mermaid
flowchart LR
  admin[Tenant's document system] -->|save, delete| source[(source.db<br>documents, groups,<br>outbox, audit)]
  source -->|outbox rows| relay[relay]
  relay -->|apply if newer| index[(index.db<br>chunks, terms,<br>access entries, cache)]
  caller[Verified caller<br>tenant + user + agent] --> session[KnowledgeSession]
  session -->|1. rights now| source
  session -->|2. locked connection| boundary[boundary.py<br>my_chunks, my_terms]
  boundary --> index
  session -->|3. versions now| source
  session --> hits[Passages with provenance]
```

There are two SQLite files. The source is the truth. The index is a copy you could delete and rebuild. A document's text, label and access list share one version number, so a change to any of them makes the indexed copy out of date.

Each search asks the source two small questions: what may this caller do right now, and are these results still the current version?

## Design decisions and trade-offs

**Put the policy in the connection.** The usual advice is "always go through the repository class". That's a convention, and conventions get forgotten. Here the session opens a read-only connection whose only readable objects are two views, `my_chunks` and `my_terms`. SQLite's authorizer callback refuses everything else. PostgreSQL does this better with row-level security, which SQLite doesn't have. The cost is a new connection and extra checks on each search.

**Intersect the rights.** Effective rights are what the tenant allows, the user has and the agent was built for. Alice may read pay bands, but the help desk agent has no `restricted` label, so Alice can't read them through it. This limits the damage if a document tricks the agent.

**Check access before ranking.** Ranking first and hiding forbidden results afterwards looks equivalent. It returns too few results and reveals that something was hidden. The leak experiment shows both this and a quieter version.

**Copy the access list, then check again.** Filtering on a copy (early binding) is fast and can be stale. Asking the source about every candidate (late binding) is current and slow. This project filters on the copy and checks versions only for the results it's about to return. If the source is down, search fails. For private documents that's the right way round, but a public product catalogue would choose differently.

**Clear a tenant's whole cache on any change.** Removing only the results that mention the changed document is cheaper. It also misses a case: a new document should appear in searches cached before it existed. A busy tenant would need something finer.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-07-tenant-safe-knowledge-base
```

## Run it

```bash
uv run python -m w07_safe_knowledge demo
```

The full output is in [expected/demo.txt](expected/demo.txt). Part 1 asks one question as three callers. Alice gets three documents through the `analyst` agent and one through the `help-desk` agent. Part 2 runs 18 attempts to get around the boundary:

```text
  ok   SQL that forgets the filter               refused
  ok   SQL that only counts hidden rows          refused
  ok   SQL that adds a foreign tenant filter     0 rows
  ok   SQL that names its own my_chunks          refused
```

The last line hides a real trap. SQLite tells the authorizer which view a read came through. An early version of this code trusted reads that came through `my_chunks`. But a query can define its own `my_chunks` with a `WITH` clause, and SQLite reports that name too. The fix is an inner view with a random name that callers never see.

Part 4 deletes a document, then counts what's left in each store and searches the raw database files for a rare word from its text.

Try other callers. There's a Bob in both tenants, and both tenants have a document called `handbook`:

```bash
uv run python -m w07_safe_knowledge search "travel approval" --user bob
uv run python -m w07_safe_knowledge search "travel approval" --user bob --tenant brindle-bank
uv run python -m w07_safe_knowledge search "transfers" --user mallory
```

Now the leak nobody plans for:

```bash
uv run python -m w07_safe_knowledge leak --foreign-docs 3
```

```text
  Filter after ranking
    asked for 5, shown 5 before, 2 after
  Filter first, but score with everyone's word counts
    inferred hidden matches: 3
```

Alice never sees the bank's text. Search scores depend on how many documents contain a word, though, so if that count covers every tenant, she can run the formula backwards. The experiment gives her the collection size and average length. A real attacker would have to estimate those.

Last, let the index fall behind:

```bash
uv run python -m w07_safe_knowledge lag --changes 60 --batch 2
```

This is a simulation of 60 changes and 180 searches. The backlog reaches 38 changes and the guard withholds 68 passages that the index would have served. None of the 54 returned passages is outdated or forbidden, according to a separate check against the source.

## Your tasks

### 1. Break the boundary on purpose

In `boundary.py`, add `"my_chunks"` to `trusted`. Predict which of the 18 attempts will now leak, then run the demo.

**Done when:** you have seen a `LEAK` line, can explain it in two sentences, and have put the code back.

### 2. Measure the cost of a slow relay

Run `lag` with `--batch` set to 0, 1, 2 and 5. Before each run, predict whether the number of withheld passages goes up or down, and what happens to the passages returned.

**Done when:** you have a four-row table of batch size, backlog, returned and withheld, and can say what users notice when the relay stops, given that nothing leaks.

### 3. Find changes the outbox missed

Restore an old index backup and the outbox won't help, because its rows are already marked done. Write `reconcile(source, index)`. It compares every source version with the index's `manifest` table and sends each difference through `index.apply`.

**Done when:** a test sets `done = 1` on a pending deletion without relaying it, runs `reconcile`, and finds zero copies left.

### 4. Add the task as a fourth limit

A user and an agent may both be allowed to read internal documents while the current job only needs public ones. Add an optional set of labels to `Caller` that can narrow the result of `authorize`, never widen it.

**Done when:** a test shows a public-only task can't read `handbook`, another shows that asking for `restricted` through `help-desk` gains nothing, and the cache keeps the two apart.

### 5. Look for a leak through time

Response time can reveal hidden documents too. Write a script that times 500 searches for a word that exists only in the other tenant, and 500 for a word that exists nowhere. Clear the `cache` table between searches.

**Done when:** you have the median and p95 for both, and a written opinion on whether an attacker across a network could tell them apart.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| A query forgets the tenant filter | `SQL that forgets the filter` in the demo | The connection refuses the base tables |
| Rights are revoked but the index is behind | Demo part 3, or `lag` | Groups are read live, versions are checked on read |
| A late write brings back a deleted document | `test_late_write_cannot_undo_a_deletion` | A tombstone keeps the version, and older writes are refused |
| A slow search caches text that was just deleted | `test_slow_search_cannot_cache_text_after_a_deletion` | The cache refuses a result computed before the last change |
| The relay dies halfway | `test_crash_between_index_and_outbox_is_repeated_safely` | The row stays pending, and applying it twice is harmless |
| An error message confirms a document exists | Read `pay-bands` and `no-such-document` as Bob | Both raise the same error |
| Agent SQL returns outdated rows | Change a document, skip the relay, call `sql` | Nothing here does. Only `search` and `read` check versions |

Some limits are worth saying plainly. The source trusts whoever calls `save`. `Caller` is assumed to come from a sign-in you've already checked. All of this runs in one Python process, so code that can import `sqlite3` can open the files directly. In production the search service would hold database credentials that can't read the base tables. Deletion covers this project's two files, not backups, logs or text already sent to a model.

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-07` runs the tests, every command above and the comparison with the saved output. One test builds random access lists and checks that the boundary agrees with a plain Python version of the rule.

## Stretch challenges

- Give each tenant its own index file. Compare isolation, open file count and the effort of a schema change.
- Record why each passage was readable (which group granted it) in the audit log, without returning it.
- Encrypt each document's text with its own key and delete the key on erasure. What does that solve for backups?
- Let a tenant administrator list everyone who can read a document, and test it against `authorize`.

## Optional integrations

**PostgreSQL row-level security.** Move the policy into `CREATE POLICY` statements and set the tenant for each transaction with `set_config`. It's free on your own machine and the data stays there. Connect as a role that doesn't own the tables, because owners skip policies unless you use `FORCE ROW LEVEL SECURITY`. No adapter is included here.

## References

- [SQLite authorizer callbacks](https://www.sqlite.org/c3ref/set_authorizer.html) and [the `secure_delete` setting](https://www.sqlite.org/pragma.html#pragma_secure_delete)
- [PostgreSQL row security policies](https://www.postgresql.org/docs/current/ddl-rowsecurity.html)
- [OWASP Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html)
- [RFC 8693: OAuth token exchange](https://www.rfc-editor.org/rfc/rfc8693), which defines subject and actor for delegated access
- AIMLJourney: [access control in RAG](https://aimljourney.com/read/w07-access-control-in-rag) and [index refresh and deletion](https://aimljourney.com/read/w07-index-refresh-and-deletion)
