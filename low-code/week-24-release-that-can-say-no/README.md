# Run a release gate that can say no

**Week 24: Platform hardening and cloud AI portability**

## The problem

Three new model versions are ready. The most accurate one is popular, and the meeting is in an hour. Somebody asks whether it still stops all the attacks the old one stopped. Somebody else asks when the backup was last restored. Nobody knows.

A good result is a gate that reads evidence, decides the same way every time, and gives reasons that a tired person can act on.

## What you will learn

- Test whether an improvement is real or luck, using paired cases.
- Compare security results attack by attack.
- Restore a database from a backup and prove that the content is the same.
- Treat a scanner that failed differently from a scanner that found nothing.
- Combine all of it with an error budget into one decision.

## Architecture

```mermaid
flowchart LR
  Q[200 paired cases] --> S[Exact sign test]
  A[30 attacks] --> R[Lost defences]
  F[Scan results<br/>and exceptions] --> G
  L[Load test] --> G
  B[(Backup)] --> D[Restore drill<br/>and hashes] --> G
  E[28 days of traffic] --> G
  S & R --> G{Gate}
  G --> Y[Release]
  G --> N[Stop, with reasons]
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| A new model must be proven better | It only must not be proven worse | The new version is cheaper or fixes a legal problem. |
| Exact test on paired cases | Compare two averages | Different cases were used for each version. Then you need a different test and more cases. |
| Any lost defence stops the release | A total score for security | Never here. A total hides which attack works again. |
| An exception has an owner and an end date | Ignore the finding | Never. An ignored finding is forgotten. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [PostgreSQL](https://www.postgresql.org/docs/17/) | 17.12 | PostgreSQL License | The database that is backed up, dropped and restored |
| [Node.js](https://nodejs.org/docs/latest-v22.x/api/) | 22.24.0 | MIT | The supplied application and load test |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | The statistics, the gate and the checks |

## Set up

You need Docker with Compose v2 and about 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-24-rel             # shows what would be downloaded
sh low-code/lab.sh setup week-24-rel --download  # downloads it, at most 230 MB
```

Images you already have from another lab are not downloaded again.

## Run it

```sh
sh low-code/lab.sh check week-24-rel
```

The old model answers 80% of the 200 cases correctly and stops 28 of 30 attacks. From `expected/decisions.csv`:

| candidate | accuracy | low | high | fixed | broken | p value | attacks stopped | decision |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| bold | 0.89 | 0.839 | 0.926 | 22 | 4 | 0.0005 | 28 | stop |
| cautious | 0.85 | 0.794 | 0.893 | 14 | 4 | 0.0309 | 29 | release |
| lucky | 0.815 | 0.755 | 0.863 | 8 | 5 | 0.5811 | 28 | stop |

- **bold** is clearly more accurate and also stops 28 attacks, but not the same 28. S11 and S23 work again.
- **lucky** fixed 8 cases and broke 5. A fair coin gives a split at least this uneven more than half of the time.
- **cautious** fixed 14 and broke 4. The chance of that by luck is about 3%.

`expected/recovery.csv` shows the drill. Both tables came back with the same hash, and seven documents written after the backup are gone. Your own load and restore times are in `out/measured-here.csv`. They differ on every computer, so they are not part of the expected results.

| File | What it is |
| --- | --- |
| `settings.json` | Limits, load and release date |
| `fixtures/quality.csv` | Right or wrong for each case and model |
| `fixtures/security.csv` | Stopped or not for each attack and model |
| `fixtures/scans.json` | Made-up scanner results |
| `fixtures/exceptions.csv` | Accepted risks with an end date |
| `sql/restore.sql` | The disaster and the restore |
| `sql/gate.sql` | Statistics, gate and checks |
| `load.mjs` | Supplied load test |
| `expected/` | The results you should get |

## Experiments

Edit the files in `low-code/week-24-release-that-can-say-no/`, then use `sh low-code/lab.sh run week-24-rel` to see the new results. `git checkout low-code/week-24-release-that-can-say-no` puts the originals back.

### 1. Use half the cases

In `sql/gate.sql`, change `FROM read_csv('fixtures/quality.csv')` to `FROM read_csv('fixtures/quality.csv') LIMIT 100` and run the lab.

**Done when:** `cautious` is no longer proven better, although its accuracy looks higher than before. Use the `low` and `high` columns to explain this to someone who wants to test with 50 cases.

### 2. Add load

Set `at_once` to 100 in `settings.json`.

**Done when:** the gate stops every candidate, and you can work out the waiting time from four workers and 20 ms of work for each request before you look at `out/measured-here.csv`.

### 3. Let the evidence go bad

Set the exit code of the `secrets` scan to 2 in `fixtures/scans.json`. Put it back, and set `release_date` to `2026-07-02`.

**Done when:** you can say why both changes stop the release, although no scanner found anything new.

### 4. Back up less often

In `sql/backup.sql`, change the number of writes after the backup from 7 to 50.

**Done when:** the gate stops because too many rows are lost. Write down how many lost rows, and how many minutes without the database, your own service could accept.

## Failure modes

Each fault replaces prepared files. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-24-rel average-instead-of-proof
sh low-code/lab.sh break week-24-rel attacks-counted-not-compared
sh low-code/lab.sh break week-24-rel backup-skips-the-audit-log
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `average-instead-of-proof` | The gate accepts any higher average. | `lucky`, which is released without proof. |
| `attacks-counted-not-compared` | The gate compares the number of stopped attacks. | `bold`, which is released although two attacks work again. |
| `backup-skips-the-audit-log` | The backup contains the table `audit_log` but not its rows. The restore reports no error. | The hash comparison. Checking that the table exists would not be enough. |

## Verify your work

- `sh low-code/lab.sh check week-24-rel` ends with "all checks passed".
- You can explain every reason in `decisions.csv` without opening the SQL.
- You can say what the restore drill proves, and what it doesn't, such as a lost server or an unreadable backup disk.
- You can name the person who may override the gate, and where that would be recorded.

## What is real and what is simulated

**Real:** the statistics, the backup with `pg_dump`, the restore with `pg_restore`, the hashes, the load test against a small local program, and the gate.

**Simulated:** the answers of all models, the attack results, the scanner findings and the 28 days of traffic. The finding IDs start with `DEMO` because they are not real vulnerabilities.

Two hundred cases can show large differences only. Testing three candidates also raises the chance that one of them looks good by luck. The database is tiny and stays on the same server, so the restore time says nothing about a real one.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All data is made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-24-rel
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

### Optional: real scanner results

This route was not run when the project was tested. A scanner such as [Trivy](https://trivy.dev/docs/latest/configuration/others/) can end with an exit code that you choose when it finds something. Convert its report to the format of `fixtures/scans.json`, and decide which exit codes mean "found something" and which mean "did not finish".

## References

- [PostgreSQL: pg_dump](https://www.postgresql.org/docs/17/app-pgdump.html)
- [PostgreSQL: pg_restore](https://www.postgresql.org/docs/17/app-pgrestore.html)
- [Google SRE workbook: error budget policy](https://sre.google/workbook/error-budget-policy/)
- [McNemar's test](https://en.wikipedia.org/wiki/McNemar%27s_test)
