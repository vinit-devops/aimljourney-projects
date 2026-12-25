# Week 37: Pay once, approve changes, and notice an edited log

**Level:** advanced · **Time:** 6 to 9 hours · **Needs:** Python 3.12, uv and basic SQL

## The problem

Harbourline Parcels, an invented courier company, pays its drivers through a bank's API. On a bad Friday the bank answered slowly. The payout program saw no answer, tried again, and some drivers were paid twice.

On Monday someone noticed that the payout limit had been raised from 1,000 to 3,000 the week before. Nobody remembered approving it. The audit log showed nothing unusual, but the person who runs the database could have changed the log too.

So there are three questions. How do you pay exactly the right amount when answers get lost? How do you make sure no one can change a limit alone? And how would you notice that history was rewritten?

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Payments | Use keys, fingerprints and a ledger so that a repeat has no effect | `payments.py`, `ledger.py` |
| Unknown outcomes | Treat a timeout as "we don't know" and find out later | `payments.py`, `bank.py` |
| Transaction ownership | Let one caller begin and end each transaction | `db.py` |
| Change approvals | Tie approvals to exact content and check the rules at the last moment | `changes.py` |
| Audit logs | Build a hash chain and say what it can't show | `audit.py`, `experiments.py` |

Read `db.py`, `audit.py` and `ledger.py` first. They are short, and the other two depend on them.

## Architecture

```mermaid
flowchart LR
  client[Client<br>key, payee, amount] --> pay[payments.py]
  pay -->|1. intent, reserve, audit| db[(Our SQLite<br>one transaction)]
  pay -->|2. same key as reference| bank[Stand-in bank<br>own database]
  pay -->|3. result, posting, audit| db
  reconcile[reconcile] -->|what happened?| bank
  reconcile --> db
  author[Author] --> changes[changes.py<br>states and rules]
  reviewers[Reviewers] --> changes
  changes -->|new limit and audit| db
  db -.->|length and last hash| outside[Checkpoint<br>kept elsewhere]
```

A payment is `sending`, `paid` or `declined`. The first state is honest: it covers a request on its way, a timeout and a crash. Only an answer from the bank ends it.

## Design decisions and trade-offs

**Save the intent before calling the bank.** If the program dies during the call, the row says what it was trying to do. The reconciler asks the bank and finishes the job. We never hold a transaction open while waiting for the bank, since that would lock the database for as long as the bank takes.

**Our key is also the bank's reference.** This makes a second attempt safe, because the bank recognizes it. "Exactly once" isn't something our side can achieve alone. If your provider has no such reference, a timeout needs a lookup and sometimes a person, and you should say so in the design.

**A fingerprint next to the key.** The same key with another amount is a bug in the client. Returning the old result would hide it, so the request is refused.

**Balances are sums.** Each posting has lines that add up to zero, in whole cents. Money that has left our hands but not arrived sits in an account called "in transit". Nothing stores a balance that could disagree with its entries. With millions of entries you would add snapshots and compare them with the sums every night.

**Approvals belong to a text.** Reviewers approve a digest of the setting, value, reason and version. Any edit makes earlier approvals worthless. The rules run again inside the transaction that applies the change, so nothing can slip in between.

**A chain and a checkpoint.** Each audit entry contains the hash of the one before it. That catches clumsy edits. Someone who can write to the table can also recompute every hash, and only a copy of the last hash kept elsewhere reveals that.

**When this would be wrong.** If your change process already runs in GitHub, use branch protection and required reviews there. Building your own makes sense for changes inside a product, such as limits and prices. For actual accounting, buy a ledger.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-37-tamper-evident-change-approvals
```

## Run it

```bash
uv run python -m w37_change_approvals demo
```

The bank is a stand-in with its own SQLite file, and no money moves. The transactions, crashes and hashes are real. In the demo a crash is an exception that nothing catches, after which both databases are opened again. One of the tests kills an actual process at the same three points. The full output is in [expected/demo.txt](expected/demo.txt).

```text
  retry without a reference  233 transfers, 33 too many, overpaid 1558.73
  one key per payout         200 transfers, 0 too many, overpaid 0.00
```

```text
  cut off the last two entries       looks fine       only 15 entries left, the checkpoint saw 17
  change an amount, recompute all    looks fine       history up to entry 17 differs from the checkpoint
```

(The second block has narrower columns than the real output.) Those two lines matter most. The chain alone reports a healthy log in both cases.

Now try it yourself:

```bash
uv run python -m w37_change_approvals storm --payouts 200 --trouble 0.6
uv run python -m w37_change_approvals change --value 200000 --log
uv run python -m w37_change_approvals crash
```

## What the log can't tell you

Even with a checkpoint, these remain:

- **Entries that were never written.** If a program skips `record`, there is no gap to find.
- **Entries that were false from the start.** The chain protects what was written, true or not.
- **Everything after the last checkpoint.** Someone can rewrite the entries since then. Frequent checkpoints make that window smaller.
- **A checkpoint in the same hands.** Whoever controls both can change both. Keep it with another team, in write-once storage or with a timestamping service.

Tamper-evident means that you can notice. It doesn't mean that nobody can do it, and a log that nobody verifies proves nothing.

## Your tasks

### 1. Predict the damage

The simple client in `storm` retries when no answer comes, and half of the losses are lost answers. Work out how many extra transfers you expect at a trouble rate of 0.1, 0.3 and 0.6 for 200 payouts. Then run each with three seeds.

**Done when:** you have a table with prediction and result, and you can explain why the extra transfers grow faster than the trouble rate.

### 2. Forget the reference

In `Payments.reconcile`, pass `None` in place of `payment.key` to `bank.pay`, then run the tests.

**Done when:** you can name the tests that failed, describe the sequence of events that pays twice, and the line is back as it was.

### 3. Add a refund

A refund returns part or all of a paid amount. It needs its own key and must never add up to more than the original payment. Correct the ledger with new entries and leave the old ones alone.

**Done when:** tests prove that a repeated refund has no effect, that two partial refunds can't exceed the payment, and that all entries still sum to zero.

### 4. Add an emergency path

Sometimes a limit has to change at 3 a.m. with one person awake. Let one person apply a change alone, with a reason, and create a follow-up that a second person must review within a day.

**Done when:** the audit log shows the exception, a function lists overdue reviews, and a test proves that the author can't review their own emergency change.

### 5. Attack it

Add an attack to `ATTACKS`, for example swapping two entries or adding a false one at the end. Predict both columns before you run the demo.

**Done when:** you have found an attack that passes even with the checkpoint, and you have written one sentence about what would catch it.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| The answer gets lost and the client retries | `storm` | One key for each payout, known to the bank |
| The program dies in the middle | `crash` | Intent saved first, then `reconcile` |
| The bank stays unreachable | `test_outcome_stays_unknown_while_the_bank_is_unreachable` | The payment stays `sending`. Alert when one is older than an hour |
| Two payouts spend the same cash | `test_money_in_transit_cannot_be_spent_twice` | The amount is set aside before sending |
| Someone edits after approval | Part 1 of the demo | Approvals are tied to a digest |
| Two changes were written from the same old value | `test_change_applies_once_and_old_drafts_go_stale` | The setting's version must still match |
| Two people help each other break the rules | Nothing here shows it | Separation of duties makes it harder. Review the log |

The names in the commands are just text here. A real system must know who is asking, through a sign-in, before separation of duties means anything.

## Verify your work

```bash
uv run pytest tests
```

Look at `test_one_key_per_payout_never_overpays`. Hypothesis chooses the number of payouts, how bad the connection is and the seed. From the repository root, `uv run python tools/validate.py week-37` also checks the commands and the saved output.

## Stretch challenges

- Replace the chain with a Merkle tree, so that you can prove one entry is in the log without handing over the rest.
- Let the bank send its results as webhooks, late, twice and out of order. Reuse `_finish`.
- Compare the bank's list of transfers with your ledger every night, and report differences in both directions.
- Two auditors keep separate checkpoints. Decide what to do when only one of them matches.

## Optional integrations

None needed. Payment providers such as Stripe have test modes with idempotency keys, which make a good next step. Use test keys only, keep them out of the repository, and send invented names. For checkpoints, object storage with a retention lock works well and costs very little for one small file a day. Check the retention time before you turn it on, because you may be unable to delete the file early.

## References

- [Stripe: idempotent requests](https://docs.stripe.com/api/idempotent_requests)
- [RFC 9162: Certificate Transparency](https://www.rfc-editor.org/rfc/rfc9162), a public log built on Merkle trees
- [SQLite transactions](https://www.sqlite.org/lang_transaction.html) and [atomic commit](https://www.sqlite.org/atomiccommit.html)
- [GitHub: about protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)
- AIMLJourney: [tamper-evident audit logs](https://aimljourney.com/read/w37-audit-logs-tamper-evident) and [payments system design](https://aimljourney.com/read/w37-payments-system-design)
