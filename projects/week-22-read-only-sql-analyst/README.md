# Week 22: Let a model write SQL without trusting its SQL

**Level:** advanced · **Time:** 6 to 9 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A shop platform wants its customers to ask questions in plain language: "What was our revenue in March?" A language model turns the question into SQL, the database runs it, and a table comes back. The prototype took one afternoon.

Then come the questions nobody asked that afternoon. What if the model writes `DELETE`? What if one shop sees the orders of another? What if a query runs for an hour? And the quiet one: what if the answer is simply wrong, looks plausible and ends up in a board report?

You'll build an analyst where the database itself refuses dangerous work, however the SQL was written. Then you'll measure how often its answers are right.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Safe execution | Stack limits that the database enforces | `guard.py` |
| Tenant isolation | Show each tenant only its rows, and attack that rule | `guard.py`, `attacks.json` |
| Schema grounding | Decide what a model must know about your tables | `grounding.py` |
| Evaluation | Score results instead of comparing SQL text | `benchmark.py` |
| Approvals | Make a human yes specific and usable once | `analyst.py` |
| Typed plugins | Offer the analyst to an agent as a validated tool | `plugins.py` |

**Text-to-SQL** means generating a query from a question. **Schema grounding** means giving the model the real table and column names, with units and allowed values, so that it doesn't have to guess. An **authorizer** is a function that SQLite calls for every table, column and action while it compiles a statement. A **CTE** is a named subquery at the start of a statement, written `WITH name AS (...)`.

Read the files in this order: `data.py`, `guard.py`, `grounding.py`, `generator.py`, `analyst.py`, `benchmark.py`, `plugins.py`.

## Architecture

```mermaid
flowchart LR
  agent[Agent or user] --> plugin[plugins.py<br>typed input, tenant from session]
  plugin --> analyst[analyst.py<br>generate, repair once]
  schema[schema.json<br>views, units, values] --> analyst
  analyst <--> model[generator.py<br>scripted fake model]
  analyst --> guard[guard.py<br>authorizer, limits]
  desk[ApprovalDesk<br>second person] --> guard
  guard --> views[Tenant views]
  views --> db[(SQLite file<br>opened read-only)]
```

The guard never inspects the SQL text. It opens a new connection for each statement and sets seven limits: a read-only file, no attached databases, a list of permitted actions and functions, tenant views, one statement per call, a work budget, and limits on rows and value sizes.

## Design decisions and trade-offs

**Enforce in the database, not with a word filter.** A filter that looks for `DELETE` refuses a product called "delete key" and misses tricks its author didn't know. The authorizer sees what the statement does after parsing. The small text check in `analyst.py` exists only for friendlier messages, and the attack list skips it.

**Allow a short list, refuse the rest.** The authorizer permits selecting, reading known views and about 30 functions. A new SQLite feature is refused until somebody decides otherwise. The price is an occasional harmless query that fails.

**Read-only mode is one layer.** A connection opened with `mode=ro` can't change the shop's file, but on its own it can attach a second file and copy every row into it. One of the tests does that. This is why the other layers exist.

**A guard needs attackers.** An obvious rule is to let a base table be read whenever SQLite names the trusted view as the source of the read. That rule leaks. SQLite reports the name of a CTE in the same place, so `WITH customers AS (SELECT * FROM raw_customers)` poses as the view and returns both tenants. Here only an inner view with a random name may read a base table. A second trap is quieter: SQLite doesn't report a column used in `JOIN ... USING (email)`. So without approval, the view contains no email address at all.

**Approval is tied to the exact statement.** Ben approves the text that Ana will run, not Ana in general. A changed query needs a new yes. Too many requests would train people to click without reading, so keep the list of sensitive columns short.

**When this design is wrong.** SQLite views fit a small embedded database. On PostgreSQL, use a role with only `SELECT` rights, row-level security and `statement_timeout`. If you only need ten fixed reports, write ten queries and let the model choose one.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-22-read-only-sql-analyst
```

## Run it

```bash
uv run python -m w22_sql_analyst demo
```

The model is a scripted fake. Its SQL uses a correct name only when the prompt contains it, and otherwise guesses from habit. The database, the limits and the scoring are real. The full output is in [expected/demo.txt](expected/demo.txt), and it ends with the benchmark:

```text
  schema in prompt      correct  wrong  lucky  error
  none                     7/24      4      0     13
  names                   11/24     12      1      0
  full                    19/24      4      1      0
```

Compare the first two rows. With table and column names in the prompt, the errors disappear and the wrong results triple. An error is visible. Revenue that is a hundred times too high, because nobody mentioned that amounts are in cents, isn't. More detail fixes that, and leaves five questions where the model misunderstood the task. No description of a column would have helped with those.

`lucky` marks a query that matches the reference on one database and fails on another. The model forgot 31 December, and one of the two test databases has no order on that day.

These scores describe a script, not any real model. What carries over is the method and the kinds of mistakes.

Try it yourself:

```bash
uv run python -m w22_sql_analyst ask "How many customers are in each city?" --tenant summit
uv run python -m w22_sql_analyst sql "SELECT city, count(*) FROM customers GROUP BY city"
uv run python -m w22_sql_analyst sql "SELECT email FROM customers"
uv run python -m w22_sql_analyst attack
uv run python -m w22_sql_analyst benchmark --schema names
uv run python -m w22_sql_analyst plugins
```

The third command is held back and exits with status 1. The fourth would exit with 1 if any attack returned rows or changed the file.

## Your tasks

### 1. Attack the guard

Spend an hour trying to see a customer of `summit` while you are `harbor`, or an email address without approval. Use the `sql` command. Add your three most promising statements to `attacks.json`, whether they work or not.

**Done when:** `attack` runs your statements and names the layer that stopped each one. If one succeeds, you've fixed the guard and written a test.

### 2. Find the most valuable sentence

Remove one note at a time from `schema.json`, such as "in cents" or the list of status values. Predict which removal costs the most correct answers, then run `benchmark` for each.

**Done when:** you have a table with the score for each removed note, and can say what your own database would need to document first.

### 3. Repair wrong results

The analyst repairs errors but can't see a wrong result. Add a check that warns when a query joins `order_items` and sums `total_cents`, since that counts orders several times. Put the warning into the answer instead of blocking it.

**Done when:** the category revenue question returns a warning, none of the 19 correct answers does, and a test covers both.

### 4. Tune the work limit

Predict how the largest permitted self-join of `orders` depends on `MAX_STEPS`. Then test joins of two and three copies with limits of 100,000, 3,000,000 and 30,000,000 steps.

**Done when:** you can state a limit that allows every benchmark question and stops a three-way join, and explain why a step limit gives more repeatable results than a time limit.

### 5. Protect small groups

A query such as the average order value of business customers in Graz might describe a single person. Add a rule that hides groups with fewer than five customers.

**Done when:** a test shows a small group being hidden, and you can describe one way to get around your rule with two allowed queries.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| The answer is wrong and looks right | `benchmark --schema names` | A benchmark, and showing the SQL with each answer |
| A wrong query matches by chance | `december` in the demo | A second database with different data |
| A query poses as a trusted view | The attack "CTE that poses as a view" | An inner view with a random name for each connection |
| One query blocks the server | The attack "endless query" | A work budget checked every 1,000 steps |
| An approval is reused for something else | `test_approval_is_for_one_statement_one_person_and_one_use` | A hash of tenant, person and statement |
| The model picks the tenant | Send `tenant` as a plugin argument | The input model refuses unknown fields |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-22-read` also runs every command above and compares the demo with the saved output.

One test builds many combinations of CTEs, base tables and unions, and checks that no row of the other tenant appears. That's evidence, not proof. The guard also depends on what SQLite reports to the authorizer, so run the tests again after an upgrade. Text stored in the database can contain instructions, too. If you ever send query results back to a model, treat them as untrusted input.

## Stretch challenges

- Move the approval desk into its own SQLite file, with an expiry time and a log of who approved what.
- Let the fake model ask a question back when "revenue" could include refunds. Measure how many wrong answers that prevents.
- Run each question three times with a real model, and compare the results. Does disagreement predict mistakes?
- Port the guard to PostgreSQL with a restricted role and row-level security, then run the same attacks.

## Optional integrations

**A real model.** Write a class with a `write(prompt, error)` method that returns one SQL statement, and pass it to `Analyst`. No adapter is included. The question and the schema go to the model, and the rows stay on your machine. A local model costs nothing, a hosted one charges per token. Expect different scores in each run.

## References

- [SQLite: compile-time authorization callbacks](https://www.sqlite.org/c3ref/set_authorizer.html), including the advice to combine them with other limits
- [SQLite: defense against the dark arts](https://www.sqlite.org/security.html) on running untrusted SQL
- [Python: sqlite3](https://docs.python.org/3/library/sqlite3.html) for `set_authorizer`, `set_progress_handler` and `setlimit`
- [Spider](https://yale-lily.github.io/spider), a well-known text-to-SQL benchmark
- [PostgreSQL: row security policies](https://www.postgresql.org/docs/current/ddl-rowsecurity.html)
- AIMLJourney: [Safe SQL execution](https://aimljourney.com/read/w22-safe-sql-execution) and [Schema grounding](https://aimljourney.com/read/w22-schema-grounding)
