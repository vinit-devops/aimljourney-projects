# Build a visual ETL job you can run twice

**Week 5: Vector retrieval and ingestion**

## The problem

A shop exports its orders as CSV files. The file mixes completed orders with cancelled and test ones, one amount is a note instead of a number, and there is a column of remarks that must not leave the team. Last month a job failed after writing its output. Somebody started it again, and the revenue report doubled.

A good result is a job that anyone can read as a picture, nine clean rows with proper types, and a second run that changes nothing.

## What you will learn

- Build a job from five connected steps: read, filter, drop, set types, write.
- Check a visual job file as strictly as you would check code.
- Use a bookmark so that a retry doesn't write the same rows again.
- Give a job a role that reaches only what it needs.
- Estimate the cost, watch the job, and remove everything afterwards.

You can finish the lab on your own computer. The AWS route is optional and can cost money.

## Architecture

```mermaid
flowchart LR
  subgraph steps [The same five steps in both places]
    S[Read CSV<br/>12 rows] --> F[Filter<br/>9 kept, 3 discarded]
    F --> D[Drop internal<br/>fields]
    D --> T[Set types]
    T --> P[Write Parquet]
  end
  B[(Bookmark:<br/>finished files)] -.skips.-> S
  P --> Q[DuckDB here,<br/>Athena in AWS]
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Bookmark of finished files | Replace the whole output each time | The data is small enough to rebuild. That is simpler and safer. |
| Discard and list the bad rows | Fail the whole job | Every row must be right, as in payroll. |
| Parquet | CSV | A person will open the file in a spreadsheet. |

A bookmark remembers files, not orders. If the same order arrives in two different files, it is written twice.

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | The local twin and all checks |
| [AWS Glue Studio](https://docs.aws.amazon.com/glue/latest/dg/author-job-glue.html) | Glue 5.1 | Paid AWS service | Optional: the visual job |
| [Amazon Athena](https://docs.aws.amazon.com/athena/latest/ug/what-is.html) | Engine version 3 | Paid AWS service | Optional: queries |

Glue 6 is the default for new jobs. The job file names version 5.1, so that a later default doesn't change what you run.

## Set up

You need Docker with Compose v2. From the repository root:

```sh
sh low-code/lab.sh setup week-05-glue             # shows what would be downloaded
sh low-code/lab.sh setup week-05-glue --download  # downloads it, about 33 MB
```

## Run it

```sh
sh low-code/lab.sh check week-05-glue
```

This runs the job twice and compares the results:

| Run | New files | Rows read | Rows written |
| --- | --- | --- | --- |
| 1 | 1 | 12 | 9 |
| 2 | 0 | 0 | 0 |

`expected/totals.csv` has 9 rows, 9 different orders and revenue of 542.60. `expected/discarded.csv` explains the three missing orders: A-1003 was cancelled, A-1009 was a test, and A-1006 has a note where the amount should be.

The checks also open `aws/visual-job.json` and confirm that the Glue job has the same steps, columns and types as the SQL that really ran.

| File | What it is |
| --- | --- |
| `fixtures/incoming/` | The twelve orders |
| `fixtures/late/` | Three more, for experiment 1 |
| `sql/etl.sql` | The local twin, step by step |
| `aws/visual-job.json` | The Glue Studio job |
| `aws/role-policy.json`, `aws/role-trust.json` | The job's permissions |
| `aws/athena.sql` | The same checks as Athena queries |

## Experiments

Change a file, then use `sh low-code/lab.sh run week-05-glue`. Results are in `low-code/.lab/week-05-glue-studio-visual-etl/out/`.

### 1. A late file arrives

Copy `fixtures/late/orders-2026-12-05.csv` into `fixtures/incoming/`. Work out by hand how many rows and how much revenue you expect.

**Done when:** you predicted 11 rows and 642.30, and can say which checks fail only because their numbers describe the old data.

### 2. Clean up after a double write

Run `sh low-code/lab.sh break week-05-glue bookmark-off`. The output now has 18 rows for 9 orders. Write a query over the Parquet files that reports the right revenue anyway.

**Done when:** your query gives 542.60, and you can explain why a correct query is not a repair. What would still be wrong for the next person?

### 3. Stop losing orders quietly

Order A-1006 was completed, but its revenue is missing from every report. Decide what the job should do with it. In `sql/etl.sql`, write such rows to a second folder, `out/needs_a_person`, instead of only leaving them out.

**Done when:** A-1006 is in the new folder, the cancelled and test orders aren't, and you have sketched the matching second branch for the visual job.

### 4. Count money exactly

In `sql/etl.sql`, change the amount from `DOUBLE` to `DECIMAL(10, 2)`. See which checks complain.

**Done when:** you have changed the checks and the type in `aws/visual-job.json` to match, and can explain why adding thousands of `DOUBLE` amounts may be off by a cent.

## Failure modes

```sh
sh low-code/lab.sh break week-05-glue
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `bookmark-off` | The second run writes all nine rows again | More rows than orders, and the revenue doubles |
| `amount-mapped-as-text` | Someone changes a type in the visual job, and nobody notices because the job still succeeds | The comparison between the job file and its tested twin |
| `role-too-wide` | "Temporary" full access to S3 | The policy check |

## Verify your work

- `sh low-code/lab.sh check week-05-glue` ends with "all checks passed".
- You can name each of the three discarded orders and its reason.
- If you used AWS: the second run wrote nothing, Athena shows 9 rows and 9 orders, and nothing is left after the teardown.

## What is real and what is simulated

**Real:** the local run, the Parquet files, the second run, the discarded rows, and the checks on the job and policy files.

**Simulated:** the orders, and Glue itself. The local bookmark is a small table that imitates Glue's. **Nobody ran the AWS route to test this lab.** The field names in `aws/visual-job.json` were checked against the Glue API reference. If the service rejects something, trust the service.

## Cost, data and cleanup

The local lab needs no account and has no internet access.

```sh
sh low-code/lab.sh stop week-05-glue
```

### Optional: run it in AWS

Use a sandbox account, never one with real data. You need the AWS CLI and permission to create a bucket, a role, a Glue job and an Athena workgroup.

**What it costs.** Glue charges per DPU-hour, by the second, with a one-minute minimum. AWS's own examples use $0.44. Two workers for three minutes come to about $0.05 a run, so plan for less than $1 with a few retries. Athena charges $5 per terabyte scanned in AWS's example, with a 10 MB minimum, so these queries cost far less than a cent. S3 and logs add cents. Prices differ by region, so check [Glue pricing](https://aws.amazon.com/glue/pricing/) and [Athena pricing](https://aws.amazon.com/athena/pricing/) first.

**What limits it.** The job stops after 10 minutes, never retries and uses two workers. The Athena workgroup cancels any query that scans more than 10 MB. That is a limit for one query. It is not a limit on your AWS bill, and AWS still charges for what a cancelled query scanned. Create an [AWS budget](https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-managing-costs.html) with an alert. A budget warns you, and doesn't stop spending by itself.

1. Copy the `aws` folder somewhere outside the repository. Replace `YOUR-BUCKET`, `YOUR-REGION` and the example account `111122223333`.
2. Create the storage, the database and the role:

   ```sh
   aws s3 mb s3://YOUR-BUCKET --region YOUR-REGION
   aws s3 cp fixtures/incoming/ s3://YOUR-BUCKET/incoming/ --recursive
   aws glue create-database --database-input Name=lowcode_week05
   aws iam create-role --role-name lowcode-week05-glue --assume-role-policy-document file://role-trust.json
   aws iam put-role-policy --role-name lowcode-week05-glue --policy-name lab --policy-document file://role-policy.json
   ```

3. Create the job with `aws glue create-job --cli-input-json file://visual-job.json`. Open AWS Glue Studio, choose the job and look at the **Visual** tab. Click each step and compare it with `sql/etl.sql`.
4. Open the **Script** tab. Glue generated this Python script from the picture. You don't need to write or read it. If you ever edit it by hand, the job stops being visual.
5. Choose **Run** and wait for it to succeed. If it fails with "access denied", add only the action the message names.
6. Create the workgroup and run `athena.sql` in it:

   ```sh
   aws athena create-work-group --name lowcode-week05 --configuration \
     "EnforceWorkGroupConfiguration=true,BytesScannedCutoffPerQuery=10000000,ResultConfiguration={OutputLocation=s3://YOUR-BUCKET/athena/}"
   ```

7. Run the job a second time without adding files. The first Athena query must still show 9 rows and 9 orders. If you reset the job's bookmark, it won't.
8. Watch it: the **Runs** tab shows duration and DPU-hours. In CloudWatch, look at the Glue metrics for the job. For a job that matters, add an EventBridge rule for failed runs. Remember that a job which succeeds and writes nothing raises no alarm.

**Remove everything**, in this order. The second command deletes all files in the bucket, so check its name first.

```sh
aws glue delete-job --job-name lowcode-week05-orders
aws s3 rb s3://YOUR-BUCKET --force
aws glue delete-database --name lowcode_week05
aws athena delete-work-group --work-group lowcode-week05 --recursive-delete-option
aws iam delete-role-policy --role-name lowcode-week05-glue --policy-name lab
aws iam delete-role --role-name lowcode-week05-glue
```

Then delete the log groups that start with `/aws-glue/` if no other job uses them, and look at the bill the next day.

## References

- [AWS Glue: visual job API](https://docs.aws.amazon.com/glue/latest/dg/aws-glue-api-visual-job-api.html)
- [AWS Glue: visual editor and generated scripts](https://docs.aws.amazon.com/glue/latest/dg/job-editor-features.html)
- [AWS Glue: job bookmarks](https://docs.aws.amazon.com/glue/latest/dg/monitor-continuations.html)
- [AWS Glue: CloudWatch metrics](https://docs.aws.amazon.com/glue/latest/dg/monitoring-awsglue-with-cloudwatch-metrics.html)
- [AWS Glue: events for failed jobs](https://docs.aws.amazon.com/glue/latest/dg/automating-awsglue-with-cloudwatch-events.html)
- [Athena: data usage limits](https://docs.aws.amazon.com/athena/latest/ug/workgroups-setting-control-limits-cloudwatch.html)
