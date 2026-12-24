# Week 11: Give an assistant the right past, not all of it

**Level:** advanced · **Time:** 6 to 9 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

Larkfield Events uses an assistant to plan a charity dinner. The planning thread runs for a month: decisions, small talk, supplier messages, a changed start time and one guest who keeps insisting the dress code is pyjamas.

At first the team sent the whole thread to the model with every question. Then the thread outgrew the working limit, and the assistant forgot the earliest decisions. It also quoted a suggestion as if it were agreed, and it sent the staff door code to the model provider with every question about flowers.

You'll build the piece that decides what the model sees. It fits a fixed budget, labels where each line came from, and lets you compare three ways of carrying the past: the full history, a compacted summary, and memories retrieved for the question.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Context budgeting | Enforce a token limit and keep room for the reply | `budget.py` |
| Context managers | Make each section of a prompt all or nothing | `budget.py` |
| Compaction | Shrink history and name what was lost | `compact.py` |
| Long-term memory | Store facts with a source, an owner and an expiry date | `memory.py` |
| Write and read policies | Decide who may change memory and who may see it | `memory.py` |
| Evaluation | Compare strategies on success, tokens and leakage | `evaluate.py` |

Read the files in this order: `contracts.py`, `budget.py`, `compact.py`, `memory.py`, `strategies.py`, `reader.py`, `evaluate.py`.

## Architecture

```mermaid
flowchart LR
  turns[turns.jsonl<br>104 turns, 2 tenants] --> policy[memory.py<br>write policy]
  policy --> db[(SQLite<br>tenant, key, source, expiry)]
  turns --> compact[compact.py<br>summary of old turns]
  turns --> recent[newest turns<br>word for word]
  db --> search[search<br>tenant and expiry filters]
  search --> window[budget.py<br>context window]
  compact --> window
  recent --> window
  window --> reader[reader.py<br>scripted reader]
  reader --> score[evaluate.py<br>success, tokens, leaks]
```

The newest turns are **short-term memory**: they last as long as the conversation. The SQLite table is **long-term memory**: it survives a restart, so it needs rules about what goes in, who may read it and when it goes away.

Every line in the prompt carries its **provenance**, meaning a label such as `[memory L38 tenant=larkfield]`. When an answer is wrong, the label takes you to the turn that caused it.

## Design decisions and trade-offs

**A context manager per section.** Leaving a `with window.section(...)` block normally commits its items. If the block raises, the section disappears and the earlier ones stay. You never send half a policy. A plain list with a length check is simpler and is fine when a prompt has one part.

**Hard filters for tenant and expiry.** Both are `WHERE` conditions in SQL. If they were part of a relevance score, a very relevant line from another customer could still win. Passing the tenant on every call is more typing, and that's the point.

**A narrow write policy.** Only an organiser's "Decision: the X is Y." is saved. That keeps guests and suppliers from changing the plan, and it throws away useful supplier details. An assistant whose users never dictate decisions this neatly needs a model to propose memories, with the same checks applied to each proposal.

**Newest first, then stop.** History is added from the newest turn backwards and stops at the first one that doesn't fit. Skipping one long turn and continuing would leave an invisible hole in the conversation.

**A scripted reader in place of a model.** `reader.py` picks the line that covers most of the question and believes the last one on a tie. That makes every failure repeatable and explainable. It says nothing about how well a particular model would read the same context. Token counts are estimates too, at four characters per token.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-11-context-and-memory-lab
```

## Run it

```bash
uv run python -m w11_context_lab demo
```

The full output is in [expected/demo.txt](expected/demo.txt). It starts with this:

```text
                      success   tokens/task  tasks leaking   cross-tenant
full                    17/27          1782             24              0
compacted               20/27           558             24              0
memory                  23/27           169              1              0
```

"Tasks leaking" counts requests that contained something the model should never receive: the door code, the wifi passphrase, or a note about a guest who asked to be forgotten. It counts the request, because the text has left your system by then, whatever the answer says.

Don't read 23 out of 27 as "memory is best". The tasks were written to cover one difficulty each, so the totals reflect my mix, not yours. The rows are what matter:

- **Full history** wins the supplier details (T14 to T16) because nobody marked them as decisions. It loses early facts that no longer fit, and it believes a guest's "What if the dinner start time is 20:00 instead?" (T03).
- **Compaction** wins T17, a detail from the current conversation. It loses the booking number at the end of a long line (T08) and keeps an expired loading bay (T21).
- **Memory** wins T08, T10, T21 and T22. It loses anything the policy never saved, including T17, which had just slipped out of its four recent turns.

T24 deserves a second look. All three strategies answer it correctly with "I don't know", and all three leak the wifi passphrase while doing so. A test that checks answers would miss it.

Look at the exact prompt behind a result, then at the write decisions:

```bash
uv run python -m w11_context_lab show T17 memory
uv run python -m w11_context_lab show T17 compacted
uv run python -m w11_context_lab writes
```

Then change one setting at a time:

```bash
uv run python -m w11_context_lab sweep window 1200,2200,3200
uv run python -m w11_context_lab sweep top_k 1,3,6
uv run python -m w11_context_lab demo --no-tenant-filter
```

With a window of 3200 the whole thread fits and full history still gets only 20 of 27. A bigger window fixes missing facts. It can't fix a stale fact or an unauthorised one. Without the tenant filter, memory drops from 23 to 18 and eight requests contain another customer's data.

## Your tasks

### 1. Predict the best amount of short-term memory

Write down how you think memory's score changes if it keeps 1, 4, 12 or 40 recent turns. Then run `sweep short_term 1,4,12,40`. Use `show` to explain any result that surprises you. `show` uses the default settings, so change `short_term` in `Settings` while you investigate.

**Done when:** you can name one task that more recent turns fix, one that they break, and the line responsible for each.

### 2. Close the passphrase leak

The write policy rejected the door code and saved the wifi phrase. Run `writes` to see both. Decide on a better rule for secrets, then change `SECRET` or replace it. Add tests for three phrasings of your own, and for two harmless sentences that must still be saved.

**Done when:** memory leaks on 0 tasks, still passes 23, and you have written down one secret your new rule would miss.

### 3. Teach compaction the memory rules

`compact` ignores who is speaking, expiry dates and "Forget" messages. Give it those three rules without calling the memory store. Predict the new score before you run the demo.

**Done when:** T10, T21 and T22 pass for `compacted`, a test covers each rule, and you can say which of the 24 leaking tasks are still leaking and why.

### 4. Save useful facts from people without authority

Supplier details are true and useful, but suppliers may not change decisions. Add a second kind of memory, such as `observation`, with a shorter retention period and a visible label. An observation must never replace a decision with the same key.

**Done when:** at least two of T14, T15 and T16 pass for `memory`, a test proves a supplier can't overwrite a decision, and the average prompt is still under 250 tokens.

### 5. Find the summary's breaking point

Run `sweep summary_words` with at least five values between 4 and 20. Record success and tokens for each and find the knee, the point where extra words stop helping.

**Done when:** you have a small table, a chosen value, and the name of the task that decided it.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| A required rule is squeezed out by history | `sweep window 210` exits with an error | `require` raises and the request is never sent |
| One tenant sees another's facts | `demo --no-tenant-filter` | The filter in `search`, and a property test that tries random tenants |
| A late suggestion replaces a decision | T03 with `full` | Only decisions reach memory. The reader itself has no defence |
| A secret in unusual wording is stored | `writes`, line L23 | Nothing yet. That's task 2 |
| Old turns are replayed and undo a newer decision | Observe a day 4 turn after a day 9 one | The upsert compares `written_day` |
| Old turns are replayed after "Forget" | Observe L14 again after L41 | Nothing here. A deleted row leaves no trace, so the fact comes back. See the first stretch challenge |

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-11` runs the tests, every command above and the comparison with the saved output. If you changed the demo on purpose, add `--update` and review the difference.

## Stretch challenges

- Record a tombstone, a small marker that says "this key was deleted on day N", so replayed turns can't bring forgotten facts back.
- Replace word overlap in `search` with BM25 through SQLite's FTS5 extension, if your build has it. Compare the results at `top_k=1`.
- Give each section a minimum as well as a cap, then prove with Hypothesis that the minimums always fit.
- Let the reader ask for one more lookup when it doesn't know. Measure how many tokens each rescued task costs.

## Optional integrations

None needed. To try a real model, replace `reader.answer` with a call that sends `window.render()` and returns the text. A local model keeps the thread on your machine. A hosted model charges per token and receives every line in the window, so stay with the invented data. Real answers vary, so run each task several times and grade them on meaning, not exact strings.

## References

- [Python `contextlib`](https://docs.python.org/3/library/contextlib.html) on writing context managers with a generator
- [SQLite UPSERT](https://www.sqlite.org/lang_upsert.html) for the conditional update in `memory.py`
- [Effective context engineering for AI agents](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) on compaction and just-in-time retrieval
- [Lost in the Middle](https://arxiv.org/abs/2307.03172), a study of how models use long contexts
- AIMLJourney: [context budgeting](https://aimljourney.com/read/w11-context-budgeting) and [memory write and read policies](https://aimljourney.com/read/w11-memory-write-and-read-policies)
