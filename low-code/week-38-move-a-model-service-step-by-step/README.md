# Move a model service step by step

**Week 38: Platform migration and continual improvement**

## The problem

A shop uses a small model to find the order number in customer messages. A new version of the service needs about half the memory for its model. Last time, the team switched everybody at once on a Friday. The new version looked healthy but refused every request, and nobody had practised going back.

A good result is a move in small steps, where each step can stop, requests go around a dead server, and going back is proven.

## What you will learn

- Measure the old version before you move anything.
- Send a small share of requests to a new version.
- Notice when that share is not a fair sample.
- Send requests around a dead server, and tell "healthy" from "works".
- Go back, and prove that nobody still reaches the new version.

## Architecture

```mermaid
flowchart LR
  K[k6<br/>made-up customers] --> C[Caddy<br/>share for each step]
  C -- 5 of 5, then 4 of 5,<br/>then half, then all --> O[Old version<br/>8-bit model]
  C -- none, 1 of 5,<br/>half, none --> N[New version<br/>4-bit model]
  K --> R[One line for each answer:<br/>who, right or wrong, how long]
  R --> D{Checks}
```

Customers only know Caddy's address. Caddy loads new settings without a restart, so each step of the move is one small file.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Small steps | Switch everybody at once | Both versions can't run together, for example because the data format changes |
| Real customers see the new version | Shadow traffic: the new version gets copies, and nobody sees its answers | A wrong answer is dangerous. You pay for every request twice. |
| Shares in a Caddy file | [KServe canary](https://kserve.github.io/website/docs/model-serving/predictive-inference/rollout-strategies/canary) | You already run models on Kubernetes |
| One request at a time | Load test | You must know how much traffic the new version can take |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [Caddy](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy) | 2.11.9 | Apache-2.0 | Shares, second try and rollback |
| [Grafana k6](https://grafana.com/docs/k6/latest/) | 2.4.0 | AGPL-3.0 | Sends requests and records the answers |
| [llama.cpp server](https://github.com/ggml-org/llama.cpp/tree/master/tools/server) | build 13719 | MIT | Runs both versions |
| [Qwen3 0.6B](https://huggingface.co/ggml-org/Qwen3-0.6B-GGUF) | 8-bit and 4-bit GGUF | Apache-2.0 | The old and the new model |

Node.js runs the checks.

## Set up

You need Docker with Compose v2 and about 4 GB of free memory, because both versions run at the same time. From the repository root:

```sh
sh low-code/lab.sh setup week-38-move             # shows what would be downloaded
sh low-code/lab.sh setup week-38-move --download  # downloads it, about 1.7 GB
```

## Run it

```sh
sh low-code/lab.sh check week-38-move
```

It took one to two minutes on our laptop. Read `steps.txt` first, then open the results in `low-code/.lab/week-38-move-a-model-service-step-by-step/out/`. Each line is one answer:

```json
{"number":4,"customer":"ana","kind":1,"status":200,"by":"new","right":true,"ms":2299}
```

| Step | Requests | Old | New | Wrong or failed |
| --- | --- | --- | --- | --- |
| 0. Only the old version | 6 | 6 | 0 | 0 |
| 1. One in five | 15 | 12 | 3 | 0 |
| 2. Half | 6 | 3 | 3 | 0 |
| 3. The new version is dead | 6 | 6 | 0 | 0 |
| 4. Back to the old version | 4 | 4 | 0 | 0 |

The new version answered six requests, all of them right. That is enough to find a broken service. It isn't enough to prove that the 4-bit model is as good as the old one. For that, use a test set as in week 3.

The times (`ms`) of both versions overlap, and they change from run to run. We make no claim about speed.

| File | What it is |
| --- | --- |
| `steps.txt` | The plan of the move |
| `caddy/*.caddy` | Who gets how much, one file for each step |
| `llama.env`, `llama-b.env` | Settings of the old and the new version |
| `load.js` | Supplied k6 script with the messages |
| `checks.json` | The checks |

## Experiments

Change a file, then use `sh low-code/lab.sh run week-38-move`. After an experiment, this command saves your changes, new files included, and puts the originals back:

```sh
git stash push -u -m "week 38 experiment" -- low-code/week-38-move-a-model-service-step-by-step
```

`git stash list` shows what you saved, and `git stash apply` brings the latest one back.

### 1. An unfair sample

In `load.js`, add two more messages to the list `texts`, in the same form as the others, so that there are five.

**Done when:** the check about every kind of message fails. Every fifth request goes to the new version, and every fifth message is of the same kind, so the new version only ever sees kind 4. All its answers are right, and you know nothing about the other four. Find a share or a number of messages that repairs it.

### 2. The same customer, the same version

In `caddy/half.caddy`, replace `weighted_round_robin 1 1` with `header X-Customer`.

**Done when:** in `2-half.jsonl`, no customer changes between versions. We saw Ana and Ben always on the new version and Cal always on the old one, so "half" became four of six. Say when a steady version matters more than an exact share.

### 3. A typing mistake during the move

Copy `caddy/half.caddy` to `caddy/typo.caddy` and write `lb_polcy` in it. In `steps.txt`, add `fails caddy caddy/typo.caddy` before the requests of step 1. The word `fails` says that this step must fail.

**Done when:** the run still passes, and step 1 still sends one in five. Caddy refuses the file, names the line and keeps the settings it had. Then find out what a wrong but valid file would do, and which check would notice.

### 4. Forget the broken server

In `caddy/half.caddy`, remove the line with `fail_duration`. Caddy no longer remembers that a server is broken, but `lb_try_duration` still gives each request a second try.

**Done when:** you have compared `3-new-is-dead.jsonl` before and after. We saw no difference: the server is gone, so the connection fails at once and the second try is quick. Say what would change if the server accepted the connection and then never answered.

## Failure modes

```sh
sh low-code/lab.sh break week-38-move healthy-but-refusing
sh low-code/lab.sh break week-38-move no-second-try
sh low-code/lab.sh break week-38-move half-a-rollback
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `healthy-but-refusing` | The new version wants a key that nobody has. Its health check is green. Only its share of the customers is hurt. | The check on the answers |
| `no-second-try` | The new version dies, and Caddy passes the error on to customers | The errors in step 3 |
| `half-a-rollback` | The team "goes back", but the new version is still in the list | Who answered after the rollback |

## Verify your work

- `sh low-code/lab.sh check week-38-move` ends with "all checks passed".
- You can say how many customers a broken new version would have hurt in step 1, and how many in a switch at once.
- You can write down, before the move, which result makes you stop.

## What is real and what is simulated

**Real:** both models, their answers, the shares, the second try, the killed server and the rollback.

**Simulated:** the customers, their messages and the traffic. There are 37 requests, one after another, on one computer.

**What "no error" means here:** six requests, sent one by one after the new version was killed, all got an answer from the old one. The server never died during an answer, and there was never more than one request at a time. With real traffic, a customer whose answer has already started can still see an error, and the old version may be too small to take everything.

<details>
<summary>What we measured in the four experiments: 28 requests on 2026-12-27</summary>

All 28 answers had status 200 and the right order number. We ran each experiment's settings directly, one after another, not as four full runs of the lab.

| Experiment | Request | Customer | Kind | Answered by | ms |
| --- | --- | --- | --- | --- | --- |
| 1. Five kinds, one in five | 1 | ana | 1 | old | 1744 |
| | 2 | ben | 2 | old | 1705 |
| | 3 | cal | 3 | old | 1798 |
| | 4 | ana | 4 | new | 1487 |
| | 5 | ben | 5 | old | 1823 |
| | 6 | cal | 1 | old | 1792 |
| | 7 | ana | 2 | old | 1987 |
| | 8 | ben | 3 | old | 2292 |
| | 9 | cal | 4 | new | 2123 |
| | 10 | ana | 5 | old | 1397 |
| | 11 | ben | 1 | old | 2074 |
| | 12 | cal | 2 | old | 1820 |
| | 13 | ana | 3 | old | 1509 |
| | 14 | ben | 4 | new | 1491 |
| | 15 | cal | 5 | old | 2307 |
| 2. Same customer, same version | 1 | ana | 1 | new | 2058 |
| | 2 | ben | 2 | new | 1173 |
| | 3 | cal | 3 | old | 1497 |
| | 4 | ana | 1 | new | 715 |
| | 5 | ben | 2 | new | 800 |
| | 6 | cal | 3 | old | 1999 |
| 3. After the refused file | 1 | ana | 1 | new | 1881 |
| 4. No `fail_duration`, new version dead | 1 | ana | 1 | old | 1502 |
| | 2 | ben | 2 | old | 1983 |
| | 3 | cal | 3 | old | 1724 |
| | 4 | ana | 1 | old | 1801 |
| | 5 | ben | 2 | old | 1390 |
| | 6 | cal | 3 | old | 2208 |

In experiment 3, `caddy reload` ended with exit code 1 and this message: `parsing caddyfile tokens for 'reverse_proxy': unrecognized subdirective lb_polcy, at /lab/caddy/typo.caddy:7`. We read the exit code in a separate run of Caddy alone. The settings before it were those of experiment 2, which is why Ana still got the new version.

</details>

We didn't run KServe or Kubernetes for this lab.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. All messages are made up. The two models use about 1.2 GB of disk space in `low-code/.models`, and other labs share them.

```sh
sh low-code/lab.sh stop week-38-move
```

## References

- [Caddy: reverse_proxy, load balancing and health](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)
- [Caddy: command line, reload](https://caddyserver.com/docs/command-line)
- [k6 documentation](https://grafana.com/docs/k6/latest/)
- [KServe: canary rollout](https://kserve.github.io/website/docs/model-serving/predictive-inference/rollout-strategies/canary)
