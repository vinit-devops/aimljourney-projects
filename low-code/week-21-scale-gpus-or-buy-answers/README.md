# Scale GPUs on the right signal, or buy answers

**Week 21: AI gateway and enterprise platform design**

## The problem

Every day at the same hour, requests climb to five times the normal level within ten minutes. New GPU replicas need six minutes to load the model. Users are turned away, yet the dashboard says the autoscaler works and GPU use is 100%.

Meanwhile finance asks why the company hosts a model at all, when a managed service sells answers by the thousand. A good result answers both questions with numbers and says what would change the answer.

## What you will learn

- See why GPU use stops being informative exactly when you need it.
- Compare scaling signals on refused requests, waiting time and GPU hours together.
- Put a price on cold starts and on spare capacity.
- Find the monthly volume where hosting becomes cheaper, and the assumptions behind it.

## Architecture

```mermaid
flowchart LR
  D[Demand curve] --> S[Simulator: one<br/>minute per step]
  A[Three signals:<br/>GPU use, waiting,<br/>waiting + arriving] --> S
  S --> R[Refused, waiting,<br/>GPU hours]
  C[Prices and<br/>average use] --> B[Cost at each<br/>monthly volume]
  B --> E[Break-even volume]
```

| Signal | What it sees | What it misses |
| --- | --- | --- |
| GPU use | How busy the current replicas are | How much demand is above 100%. It asks for 25% more, whether demand is double or tenfold. |
| Waiting requests | That there is already a line | The line that is about to form |
| Waiting and arriving | Demand as it comes in | Nothing in this lab, but arrivals can be noisy, and short spikes cost money |

The second part compares paying for whole replicas around the clock, plus the people who run them, with paying for each request. `average_use` is the assumption that matters most. A replica that is busy a third of the time costs three times as much for each answer.

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [Node.js](https://nodejs.org/docs/latest-v22.x/api/) | 22.24.0 | MIT | The supplied simulator |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Costs, break-even and checks |

## Set up

You need Docker with Compose v2 and about 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-21-sc             # shows what would be downloaded
sh low-code/lab.sh setup week-21-sc --download  # downloads it, at most 110 MB
```

Images you already have from another lab are not downloaded again.

## Run it

```sh
sh low-code/lab.sh check week-21-sc
```

The same four-hour demand curve is served three times. A spot interruption takes three replicas away at minute 130. From `expected/signals.csv`:

| signal | served | refused | longest wait min | gpu hours | most replicas | usd per 1000 served |
| --- | --- | --- | --- | --- | --- | --- |
| waiting and arriving | 64590 | 210 | 4.8 | 25.4 | 12 | 0.71 |
| waiting requests | 64380 | 420 | 7.5 | 23.9 | 12 | 0.67 |
| gpu use | 61380 | 3420 | 5.0 | 25.0 | 12 | 0.73 |

Scaling on GPU use refuses about 5% of all requests and costs nearly as much as the best signal. It adds replicas in small steps, and each step waits for a cold start.

`expected/volumes.csv` compares hosting with buying:

| requests per month | replicas | hosted usd | managed usd | cheaper |
| --- | --- | --- | --- | --- |
| 250000 | 2 | 4128 | 600 | buy |
| 500000 | 2 | 4128 | 1200 | buy |
| 1000000 | 2 | 4128 | 2400 | buy |
| 2000000 | 3 | 5442 | 4800 | buy |
| 3000000 | 4 | 6756 | 7200 | host |
| 5000000 | 6 | 9384 | 12000 | host |
| 10000000 | 12 | 17268 | 24000 | host |

With these prices, hosting is cheaper from 2.82 million requests a month.

| File | What it is |
| --- | --- |
| `settings.json` | Speed, cold start, signals, spot loss and prices |
| `demand.csv` | Requests for each of 240 minutes |
| `simulator.mjs` | Supplied simulator |
| `sql/report.sql` | Results, break-even and checks |
| `expected/` | The results you should get |

## Experiments

Edit the files in `low-code/week-21-scale-gpus-or-buy-answers/`, then use `sh low-code/lab.sh run week-21-sc` to see the new results. `git checkout low-code/week-21-scale-gpus-or-buy-answers` puts the originals back.

### 1. Shorten the cold start

Set `cold_start_minutes` to 1 in `settings.json` and run the lab.

**Done when:** you can say what happens to the difference between the three signals, and compare the value of a faster model load with the value of a better signal.

### 2. Buy your way out

Keep the slow cold start and set `min_replicas` to 8. Then put it back and set the GPU use target to 0.5 instead of 0.8.

**Done when:** you have three ways to refuse nobody, or nearly nobody, with the GPU hours of each, and you can say which one you would defend to finance.

### 3. Find the assumption that decides everything

Set `average_use` to 0.2, then to 0.6.

**Done when:** you can explain why hosting never wins at 0.2 (the lab reports 20,000,000, the end of its search range) and wins from 1.72 million at 0.6.

### 4. Leave out the people

Run the fault `people-are-free` and compare the two versions of the hosted cost.

**Done when:** you can list three more costs that this comparison leaves out, such as testing a new model version, and say in which direction each one moves the break-even point.

## Failure modes

Each fault replaces prepared files. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-21-sc refusals-not-counted
sh low-code/lab.sh break week-21-sc people-are-free
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `refusals-not-counted` | Requests turned away disappear from the log. | The sum of served, refused and waiting requests, which no longer matches the arrivals. |
| `people-are-free` | The cost table leaves out the people who run the service. | The break-even point, which no longer agrees with the table. |

## Verify your work

- `sh low-code/lab.sh check week-21-sc` ends with "all checks passed".
- You can explain to a colleague why 100% GPU use can mean "a bit busy" or "ten times too much".
- Your choice between hosting and buying names the volume, the average use and the date when you will check again.

## What is real and what is simulated

**Real:** the scaling rules, the queue arithmetic and the cost formulas.

**Simulated:** demand, replica speed, cold starts, the spot interruption and every price. The prices are round numbers for practice, not quotes from any provider.

All requests are the same size here. Real ones differ a lot in length, so real capacity planning needs tokens, not requests. Quality is also treated as equal, which you would have to test first.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All data is made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-21-sc
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

## References

- [Kubernetes: horizontal pod autoscaling](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/)
- [KEDA: scaling on events and queues](https://keda.sh/docs/latest/concepts/)
- [Google SRE book: handling overload](https://sre.google/sre-book/handling-overload/)
