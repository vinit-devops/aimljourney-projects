# Build on a job API that says no in time

**Week 29: Capacity and API design**

## The problem

A service turns long documents into summaries. One job takes minutes, so the API gives you a number and you come back later. In the first month a customer was billed twice after a timeout, jobs were missing from the list, and on a busy Monday everybody waited an hour and then got an error.

A good result is an API that accepts a repeat without doing the work twice, a list that is complete while it changes, and a queue that says no early, at a load you predicted.

## What you will learn

- Use a key to make a repeated request safe.
- Page through a list that changes under you.
- Give a job to one worker at a time, even when a worker gets stuck.
- Calculate the load a pool of workers can carry.
- Choose a queue length from the wait that users accept.

## Architecture

```mermaid
flowchart LR
  C[n8n client] -- key --> S{Seen this<br/>key?}
  S -- no --> J[(Jobs)]
  S -- same request --> J
  S -- other request --> X[409]
  C -- after = last id --> J
  W[Workers] -- lease and token --> J
  L[Load test] --> Q{Place in<br/>the queue?}
  Q -- yes --> P[2 workers,<br/>50 ms each]
  Q -- no --> R[429]
```

You own the client flow and `settings.json`. The API is supplied: a small server on a real SQLite database.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Pages that start after the last id | Page numbers | The list never changes, or people need to jump to page 7. |
| A short queue and a 429 | A long queue | Nobody waits for the answer, such as a nightly batch. |
| A lease with a token | A lock held until the worker is done | Never when a worker can die with the lock in its hand. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [n8n](https://docs.n8n.io/) | 3.7.6 | Sustainable Use License: source-available, free for internal use, not open source | The API client |
| [Node.js](https://nodejs.org/docs/latest-v22.x/api/) | 22.24.0 | MIT | The supplied API and load program |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Predictions and checks |

## Set up

You need Docker with Compose v2 and about 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-29             # shows what would be downloaded
sh low-code/lab.sh setup week-29 --download  # downloads it, at most 430 MB
```

Images you already have from another lab are not downloaded again.

## Run it

```sh
sh low-code/lab.sh check week-29
```

The run takes under a minute. Look at these results in order:

1. `expected/repeated_requests.csv` lists the three repeats. Two got a 200 with the number of the first job. The third used an old key for another document and got a 409.
2. `expected/lost_from_the_list.csv` is empty, although jobs were archived and added while the client was reading.
3. `expected/lease_story.csv` shows worker A waking up after its lease ended. Its token is 1, the job now has token 2, and the API answers 409.
4. `expected/prediction.csv` was calculated, not measured:

| Requests per second | Capacity | Load | Queue full after |
| --- | --- | --- | --- |
| 20 | 40 | 50% | never |
| 36 | 40 | 90% | never |
| 60 | 40 | 150% | 1.0 second |

Compare it with `low-code/.lab/week-29-job-api-that-says-no/out/measured-here.csv`. In the recorded test run the first refusal came after 0.93 seconds. The last two columns there compare the jobs counted in the system with Little's law: arrivals per second times seconds in the system.

Then open the flow and follow the data through it:

```sh
sh low-code/lab.sh open week-29
```

Go to <http://localhost:5678>, create the local owner account with a made-up email, and open **Week 29: a client for the job API**. Choose **Execute workflow** and open **Read all pages** to see each page.

To keep an edited workflow, use **Download** in the n8n menu and save it over the file in `workflow/`. Then run `sh low-code/lab.sh run week-29`.

| File | What it is |
| --- | --- |
| `workflow/job-client.json` | The client, ready to import |
| `fixtures/jobs.csv` | 27 requests, three of them repeats |
| `settings.json` | Page size, lease time, workers, queue and load |
| `stub/server.mjs` | Supplied job API |
| `load.mjs` | Supplied load program |
| `sql/report.sql` | Predictions and checks |
| `expected/` | The results you should get |

## Experiments

Edit the files in `low-code/week-29-job-api-that-says-no/`, then use `sh low-code/lab.sh run week-29` to see the new results. `git checkout low-code/week-29-job-api-that-says-no` puts the originals back.

### 1. Predict another pool

You get 3 workers that need 80 ms for each job. Calculate the capacity and the moment the queue fills at 60 requests per second. Then change `workers` and `work_ms` in `settings.json` and run the lab.

**Done when:** your numbers match `prediction.csv` (38 a second, full after 0.9 seconds), and the measured refusal comes close.

### 2. Choose the queue from a promise

You promise that nobody waits longer than 400 ms. Calculate how many waiting places that allows with the original workers. Then set `waiting_places` and run the lab.

**Done when:** `longest_ms` stays below 400 (13 places give about 390 on the test computer), and you can say what you gave up for it: more people get a 429.

### 3. Let worker A come back in time

In the node **2 Worker A is stuck**, change 31000 to 20000. Predict the five status codes before you run it.

**Done when:** you can explain why both workers now succeed, why worker B's token is 1, and why the check "a worker whose lease ended cannot finish the job" fails without anything being wrong.

### 4. Lose jobs with page numbers

In **Read all pages**, rename the pagination parameter from `after` to `page` and set its value to `{{ $pageCount + 1 }}`. Run the lab, then set `page_size` to 8 and run it again.

**Done when:** you can predict how many jobs go missing from the number of pages, and explain why a larger page hides the mistake without fixing it.

## Failure modes

Each fault replaces prepared files. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-29 pages-by-number
sh low-code/lab.sh break week-29 queue-without-an-end
sh low-code/lab.sh break week-29 keys-forgotten
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `pages-by-number` | The client asks for page 1, 2, 3. Each time an old job is archived, every later job moves up by one place and one is skipped. | The comparison of the list with the jobs in the database. The client itself sees no error. |
| `queue-without-an-end` | The queue accepts everything. Nobody is refused, and everybody waits longer and longer. | The checks on refusals and on the longest wait. |
| `keys-forgotten` | The server treats each repeat as a new job, so the work is done and billed twice. | The count of jobs for each key. |

## Verify your work

- `sh low-code/lab.sh check week-29` ends with "all checks passed".
- You can name the status codes 200, 202, 409 and 429 from this lab and say what a client should do with each.
- You can calculate the capacity of 3 workers with 80 ms of work without running anything.
- You can explain why worker A got a 409 although its work was correct.

## What is real and what is simulated

**Real:** the API, the SQLite database, the HTTP calls, the pagination, the load on a fixed schedule and the refusals.

**Simulated:** the work, which is a wait of 50 ms, and the 31 seconds in which worker A is stuck. The lease test moves a clock instead of waiting.

Requests arrive at even distances. Real users come in bursts, so a real queue already grows below its capacity. All workers also take the same time here. Treat the predicted moment as the best case.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All data is made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-29
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

## References

- [n8n: HTTP Request node and pagination](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.httprequest/)
- [RFC 6585: status code 429](https://www.rfc-editor.org/rfc/rfc6585)
- [SQLite: row values and scrolling windows](https://www.sqlite.org/rowvalue.html)
- [AWS Builders' Library: avoiding insurmountable queue backlogs](https://aws.amazon.com/builders-library/avoiding-insurmountable-queue-backlogs/)
