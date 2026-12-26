# Find the slow part of a streaming server

**Week 27: Inference integration & Python performance**

## The problem

A streaming assistant feels fine when you try it alone. With sixty users it crawls. The team has three theories and has already rewritten the part that was easiest to rewrite. Nothing improved.

A good result is a measurement that tells the theories apart. You know which fix helps the user, which one saves memory and which one saves money, and you can prove it before anyone rewrites code.

## What you will learn

- Measure the time to the first token under load, not the average of single tries.
- Send load on a schedule, so a slow server can't slow down its own test.
- Use counts for problems that a stopwatch misses.
- Check that work stops when the user has gone.
- Change one thing at a time and keep the evidence.

## Architecture

```mermaid
flowchart LR
  L[60 requests,<br/>one every 25 ms] --> P[Prepare<br/>30 ms]
  P --> T[Make tokens]
  T --> B[Buffer and send]
  B --> U[User reads,<br/>or leaves early]
  L & U --> M[Timings]
  P & T & B --> C[Counts]
  M & C --> D[SQL: which problem<br/>does each variant have?]
```

The server has three switches in `settings.json`. Each variant is one combination of them. The load program sends the same requests to every variant.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Requests on a fixed schedule | Each user waits for the answer before asking again | Your real users do exactly that, such as a batch job. |
| Count bytes and tokens | Only measure time | The work is so small that nobody pays for it. |
| One fix in each variant | Fix everything at once | Never while you still look for the cause. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [Node.js](https://nodejs.org/docs/latest-v22.x/api/) | 22.24.0 | MIT | The supplied server and load program |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Latencies, diagnosis and checks |

## Set up

You need Docker with Compose v2 and about 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-27             # shows what would be downloaded
sh low-code/lab.sh setup week-27 --download  # downloads it, at most 120 MB
```

Images you already have from another lab are not downloaded again.

## Run it

```sh
sh low-code/lab.sh check week-27
```

The lab runs five variants of the same server and takes under a minute. `expected/diagnosis.csv` says which problem each one has:

| Variant | First token too late | Copies too much | Works for nobody |
| --- | --- | --- | --- |
| as found | yes | yes | yes |
| fix prepare | no | yes | yes |
| fix buffer | yes | no | yes |
| fix leaving | yes | yes | no |
| all fixed | no | no | no |

Your own times are in `low-code/.lab/week-27-find-the-slow-part/out/measured-here.csv`. In the recorded test run, 95% of the first tokens arrived within 394 ms as found and within 42 ms when fixed.

Now open `out/counts.csv`. To send 1,440 tokens of 400 bytes, the server as found copied 7.2 million bytes instead of 576,000. It also made 239 tokens for the 12 users who had already left. No timing shows either of these.

| File | What it is |
| --- | --- |
| `settings.json` | The load, the reply and the variants |
| `fixtures/budget.csv` | The latency budget |
| `stub/server.mjs` | Supplied streaming server |
| `load.mjs` | Supplied load program |
| `sql/report.sql` | Latencies, diagnosis and checks |
| `expected/` | The results you should get |

## Experiments

Edit the files in `low-code/week-27-find-the-slow-part/`, then use `sh low-code/lab.sh run week-27` to see the new results. `git checkout low-code/week-27-find-the-slow-part` puts the originals back.

### 1. Find the load where the problem hides

Preparing a request blocks the server for 30 ms, and a request arrives every 25 ms. Predict what happens at one request every 40 ms. Then set `every_ms` to 40 in `settings.json` and run the lab.

**Done when:** the first token looks fine in every variant, and you found the column in `measured-here.csv` that still gives the blocking step away: the rest of the reply takes almost three times as long.

### 2. Make the replies longer

Copying again for each token costs little for short replies. Set `tokens` to 96, four times as many. Before you run it, predict how `bytes_copied` grows for `as found` and for `fix buffer`.

**Done when:** you can explain why one number grew about 4 times and the other about 16 times.

### 3. Put a price on users who leave

Set `leave_early_every` to 2, so half of the users leave after four tokens. Compare `tokens_made` in `as found` and `fix leaving`.

**Done when:** you can say which share of the tokens was made for nobody (about 40%), and what that means for a bill per GPU hour.

### 4. Write a budget you can defend

`fixtures/budget.csv` allows 200 ms for the first token. Prepare takes 30 ms and the model 6 to 10 ms. Lower the limit until the fixed server fails on your computer, then choose a value you would promise to users far away from the server.

**Done when:** your budget has a row for the network and one for spare time, and you can explain why you did not promise the best number you measured.

## Failure modes

Each fault replaces prepared files. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-27 load-waits-for-the-server
sh low-code/lab.sh break week-27 nobody-tells-the-server
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `load-waits-for-the-server` | The load program waits for each answer before it sends the next request. The server never has two users at once. | The comparison of planned and real start times. All variants now look equally slow, so the test can no longer tell which fix works. |
| `nobody-tells-the-server` | The "fixed" server keeps making tokens for users who left. | The count of tokens made after leaving. No user would ever complain about this. |

## Verify your work

- `sh low-code/lab.sh check week-27` ends with "all checks passed".
- You can name one problem that latency shows and two that it doesn't.
- You can explain why `fix buffer` and `fix leaving` don't make the first token faster.
- Your budget says what is left for the network after the parts you measured.

## What is real and what is simulated

**Real:** the server, the connections, the load, the blocked process, the copied bytes, the users who leave and every timing in `out/measured-here.csv`.

**Simulated:** the model. A token is a wait of 6 ms and 400 bytes of the letter x.

All timings depend on your computer, so the lab compares variants and never expects an exact number. The supplied server is written in JavaScript, but the same three problems exist in Python servers: one event loop, a string that grows by copying, and a task that nobody cancels.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All data is made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-27
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

### Optional: a real model server

This route was not run when the project was tested. A real server reports its own time to first token; [vLLM's metrics](https://docs.vllm.ai/en/latest/design/metrics.html) include it. Keep the method: a fixed schedule, one change at a time, and a count of the work done for users who left.

## References

- [Node.js: don't block the event loop](https://nodejs.org/en/learn/asynchronous-work/dont-block-the-event-loop)
- [Grafana k6: open and closed models](https://grafana.com/docs/k6/latest/using-k6/scenarios/concepts/open-vs-closed/)
- [Python asyncio: running blocking code](https://docs.python.org/3/library/asyncio-dev.html#running-blocking-code)
- [vLLM: metrics](https://docs.vllm.ai/en/latest/design/metrics.html)
