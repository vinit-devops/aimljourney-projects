# Pay once, approve changes and notice an edited log

**Week 37: Payments, auditability, change management**

## The problem

A marketplace pays its shops and refunds its customers. An app that lost the answer to a payment sent it again, and the customer paid twice. A support agent approved a refund they had requested. When the finance team wanted to know who did what, someone with database access could have changed the log, and nobody could prove they hadn't.

A good result is a ledger where a retry moves no money, refunds that need the right people, and a log whose owner can't change it unnoticed.

## What you will learn

- Record money as double entries that must balance.
- Use an idempotency key, and refuse a key that comes back with another request.
- Keep approval rules in a policy with its own tests, outside the payment code.
- Chain log lines with hashes, and see exactly what a chain can't prove.
- Compare your ledger with a bank statement.

## Architecture

```mermaid
flowchart LR
  A[Payment attempts<br/>with a key] --> L[(Ledger<br/>two entries, sum zero)]
  C[Refund requests] --> O{OPA policy:<br/>enough other people?} -- allowed --> L
  L --> G[(Log: each line<br/>holds the hash<br/>of the line before)]
  O -- every decision --> G
  G --> N[Anchor: last hash,<br/>kept outside the database]
  G --> V{Chain complete?<br/>Anchor still there?}
  N --> V
  B[Bank statement] --> R{Same payments?}
  L --> R
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Rules checked by the database | Rules only in the application | Never for money. A second application would bypass them. |
| Policy in OPA | Approval rules in SQL | One small rule that never changes. |
| Hash chain and an anchor outside | Trust the database permissions | Nobody has to convince anyone outside the team. |
| Refuse when the policy gives no answer | Allow and check later | A short delay is worse than a wrong payment. That is rare. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [PostgreSQL](https://www.postgresql.org/docs/17/sql-createtrigger.html) | 17 | PostgreSQL License | Ledger, constraints, log and checks |
| [Open Policy Agent](https://www.openpolicyagent.org/docs/policy-language) | 1.23.3 | Apache-2.0 | Approval rules and their tests |

## Set up

You need Docker with Compose v2. From the repository root:

```sh
sh low-code/lab.sh setup week-37             # shows what would be downloaded
sh low-code/lab.sh setup week-37 --download  # downloads it, at most 150 MB
```

## Run it

```sh
sh low-code/lab.sh check week-37
```

The line "permission denied for table audit" is expected. It is the first attack being refused.

1. Read `policy/changes.rego` and its tests. OPA runs the tests before anything else happens.
2. Compare `expected/payments.csv` with `fixtures/payments.csv`. Attempt 3 is a retry. Attempt 5 uses an old key for ten times the amount.
3. In `expected/decisions.csv`, find out why four of the six changes are refused.
4. Read `expected/attacks.csv` next to `db/attacks.sql`.

| Attack on the log | Refused by the database | Chain broken at | Anchor gone |
| --- | --- | --- | --- |
| The application edits a line | yes | – | no |
| The owner edits a line | no | line 5 | no |
| The owner edits a line and rebuilds all hashes | no | – | **yes** |
| The owner deletes the last lines | no | – | **yes** |

The last two rows are the point of this lab. The chain looks perfect, because whoever owns the table can calculate hashes too. Only the line kept elsewhere shows that history changed.

| File | What it is |
| --- | --- |
| `policy/rules.json` | Roles, limits and allowed kinds of change |
| `policy/changes.rego`, `changes_test.rego` | The rules and their tests |
| `db/ledger.sql`, `db/pay-function.sql` | Accounts, entries and the payment function |
| `db/ask-policy.sql` | Asks OPA about each change |
| `db/audit.sql`, `db/anchor.sql`, `db/attacks.sql` | The log, its anchor and the attacks |

## Experiments

Change a file, then use `sh low-code/lab.sh run week-37`. Results are in `low-code/.lab/week-37-pay-once-and-notice-an-edited-log/out/`.

### 1. Change a rule, and let the tests stop you

The shop wants to give small gifts. Add `"gift"` to `kinds` in `policy/rules.json` and run the lab.

**Done when:** the lab stops before any payment, because a test still says gifts are refused. Change that test to another unknown kind, and see change C6 allowed. Say why the check on approved changes now fails, and who should have to approve a change to the rules.

### 2. Lose the policy service

In `steps.txt`, start only `postgres`.

**Done when:** all six changes are refused with "no answer from the policy service". Find the line in `db/ask-policy.sql` that makes this the default, and say what a queue of waiting refunds would cost the shop.

### 3. Explain the bank statement

The bank shows pay-007 over 15.00, and the ledger doesn't know it. Add it to `fixtures/payments.csv` as a ninth attempt from `customer-ben` to `shop-music`.

**Done when:** `bank_differences.csv` is empty except for its header, and only the check that expects a difference fails. Then name two situations in which booking it like this would be wrong.

### 4. Beat the anchor

In `db/attacks.sql`, write one more log line with `write_audit` after the anchor is read and before the first attack. Let attack 4 delete only that line, with `seq > 14`.

**Done when:** the attack isn't noticed at all. Use this to decide how often the anchor must be saved, where it should go, and who may write there.

## Failure modes

```sh
sh low-code/lab.sh break week-37 retry-charges-again
sh low-code/lab.sh break week-37 approve-your-own
sh low-code/lab.sh break week-37 anchor-in-the-same-database
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `retry-charges-again` | The key is stored but nothing makes it unique. The retry pays again, and so does the changed amount. | The checks on keys, and the bank statement |
| `approve-your-own` | Someone removed the rule against approving yourself, and its test too. All remaining tests pass. | The check on which changes moved money |
| `anchor-in-the-same-database` | The anchor sits next to the log and is "always up to date", also after an attack | The attacks that rebuild or shorten the log |

## Verify your work

- `sh low-code/lab.sh check week-37` ends with "all checks passed".
- You can say which rule the database enforces, which one the policy decides, and why.
- You can explain what a hash chain proves without an anchor, and what it doesn't.
- You can name the time window in which an attacker isn't noticed.

## What is real and what is simulated

**Real:** the ledger rules, the permissions, the hashes and the attacks run in Postgres. OPA runs its tests and answers each question over the network. The anchor is a file in a folder that Postgres can read but not write.

**Simulated:** the customers, the bank statement and the payments. No money or card data is involved. Attempts run one after the other, so two retries at the same moment aren't shown, although the unique key covers them. The attacks are undone after each test.

The folder with the anchor is on your computer, so you could change it. A real anchor belongs in a separate account, in storage that can't be overwritten, or with someone outside the team. This lab teaches mechanisms. It isn't a payment system, and it doesn't cover the rules for card data.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. All names and amounts are made up. The database has no password, because nothing outside the lab can reach it.

```sh
sh low-code/lab.sh stop week-37
```

## References

- [PostgreSQL: constraint triggers](https://www.postgresql.org/docs/17/sql-createtrigger.html)
- [PostgreSQL: binary functions, including SHA-256](https://www.postgresql.org/docs/17/functions-binarystring.html)
- [Open Policy Agent: testing policies](https://www.openpolicyagent.org/docs/policy-testing)
- [Open Policy Agent: REST API](https://www.openpolicyagent.org/docs/rest-api)
- [Stripe: idempotent requests](https://docs.stripe.com/api/idempotent_requests)
