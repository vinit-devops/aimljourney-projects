# Share two models through a real gateway

**Week 21: AI gateway and enterprise platform design**

## The problem

Three teams call one model server directly. A nightly batch job slows down customer support. A trial user spent the month's money in an afternoon. When the server went down, all three teams were down too. The platform team then added a backup model, but at the next outage support still got errors.

A good result is one address for all teams, with their own keys and limits, a backup that really takes over, and a bill you can check.

## What you will learn

- Put a gateway in front of two model servers.
- Give each team a key with its own models, speed and money.
- Find out why a configured backup may not be used.
- Work out how far a budget can be passed.
- Check a bill against tokens and prices.

## Architecture

```mermaid
flowchart LR
  A[support] & B[batch] & C[trial] -- own key --> G{LiteLLM:<br/>key, model, speed,<br/>budget}
  G -- refused --> X[401, 403, 429 or 422]
  G -- assistant --> M[llama.cpp<br/>8-bit model]
  G -. when it fails .-> N[llama.cpp<br/>4-bit model]
  G --> D[(PostgreSQL:<br/>keys and costs)]
  D --> S[Costs by team<br/>and server]
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| A gateway product | Your own small gateway | You need one or two rules, and want nothing else to look after. |
| A smaller model as backup | A second copy of the same model | Answers must not get worse in an outage, and you can pay for idle capacity. |
| Add up costs after each answer | Reserve the highest cost before it | Going over a budget is never acceptable. The other gateway lab of this week does that. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [LiteLLM](https://docs.litellm.ai/docs/simple_proxy) | 1.112.9 | MIT, except its `enterprise` folder | The gateway |
| [llama.cpp server](https://github.com/ggml-org/llama.cpp/tree/master/tools/server) | build 13719 | MIT | Two model servers |
| [Qwen3 0.6B](https://huggingface.co/ggml-org/Qwen3-0.6B-GGUF) | 8-bit and 4-bit GGUF | Apache-2.0 | The models |
| [PostgreSQL](https://www.postgresql.org/docs/17/app-psql.html) | 17 | PostgreSQL License | Keys and cost records |

curl sends the requests and Node.js runs the checks.

> **Pin your gateway.** A gateway holds every key and sees every prompt. In 2026, attackers published poisoned LiteLLM releases twice. We checked the publisher's signature on this image before using it, and the lab names the image by its hash. Do the same before you use a gateway at work.

## Set up

You need Docker with Compose v2 and about 5 GB of free memory for it. From the repository root:

```sh
sh low-code/lab.sh setup week-21-share             # shows what would be downloaded
sh low-code/lab.sh setup week-21-share --download  # downloads it, at most 2.5 GB
```

## Run it

```sh
sh low-code/lab.sh check week-21-share
```

Results are in `low-code/.lab/week-21-share-models-through-a-gateway/out/`. For each request there is an answer (`.json`) and the headers (`.txt`).

1. Read `litellm.yaml`, then `requests/key-*.json`. These are all the rules.
2. Open `support-1.txt`. The header `x-litellm-model-api-base` names the server that answered. The answer itself only says `assistant`.
3. Look at the refusals:

| Request | Status | Reason |
| --- | --- | --- |
| `nobody` | 401 | Unknown key |
| `sneaky` | 401 | Support tried to make a key for itself |
| `trial-forbidden` | 403 | The key has no access to that model |
| `batch-3` | 429 | Third request, and two are allowed each minute |
| `trial-2` | 422 | The budget is used up |

4. Compare `trial-1` with the budget in `key-trial.json`. The answer cost $0.00068 and the budget was $0.0005. The gateway knows the cost only after the answer, so a budget can be passed by whatever is running at that moment.
5. Open `outage-1.txt`. The main server is dead, and the answer comes from `llama-b`.
6. Open `spend.csv`:

| Team | Server | Answers | Cost |
| --- | --- | --- | --- |
| batch | main | 2 | $0.001360 |
| support | backup | 3 | $0.001155 |
| support | main | 1 | $0.000680 |
| trial | main | 1 | $0.000680 |

Token counts can differ a little on your computer. The check calculates every cost again from the tokens.

| File | What it is |
| --- | --- |
| `litellm.yaml` | Models, prices, fallback and cooldown |
| `requests/key-*.json` | What each team may do |
| `requests/*.curl` | Which requests are sent, in which order |
| `db/settle.sql` | Waits until all costs are booked |
| `db/spend.sql` | Costs by team and server |

## Experiments

Change a file, then use `sh low-code/lab.sh run week-21-share`. `git checkout low-code/week-21-share-models-through-a-gateway` puts the originals back.

### 1. Predict the overshoot

Set the trial budget to 0.001 and send the trial question three times more in `requests/3-over-budget.curl`, each with its own output names. Predict which one is refused.

**Done when:** you have seen two answers and then refusals, with $0.00136 spent. You can state the rule for how far one team can pass its budget, and what happens to that number if the team sends 50 requests at once.

### 2. Take away the backup

Delete the `fallbacks` line in `litellm.yaml`.

**Done when:** all three requests in the outage fail with 500, and the message says that no fallback was attempted. Then run the fault `backup-not-allowed` and compare. There the message says that the fallback was skipped, and why. Say which of the two is harder to notice before an outage.

### 3. Answer from memory

Under `litellm_settings`, add `cache: true` and `cache_params: { type: local }`. All teams ask the same question.

**Done when:** you have found these three things. `batch-2` comes from the cache and costs nothing. `batch-1` doesn't, although support had asked the same question before, because the cache is kept apart for each key. And support gets answers in the outage without the backup. Say what a team loses when an old answer hides an outage.

### 4. Read the books too early

Remove `psql db/settle.sql` from `steps.txt`.

**Done when:** you have compared the number of backup answers in `spend.csv` with the three that support received. We saw only two, because the last cost wasn't booked yet. Say how old a number on a cost dashboard may be, and why a budget must not depend on it.

## Failure modes

```sh
sh low-code/lab.sh break week-21-share backup-not-allowed
sh low-code/lab.sh break week-21-share no-rate-limit
sh low-code/lab.sh break week-21-share prices-forgotten
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `backup-not-allowed` | The backup is set up, but the support key may not use it. The gateway skips it and says so in the error. | The outage test. Nothing looks wrong before. |
| `no-rate-limit` | The batch team can take all the capacity | The third request in a minute |
| `prices-forgotten` | The model has no price. Every answer costs $0, so no budget is ever used up. | The budget test, and the bill calculated from tokens |

## Verify your work

- `sh low-code/lab.sh check week-21-share` ends with "all checks passed".
- You can explain each refusal from one line of settings.
- You tested the backup by killing the main server, not by reading the settings.
- You can say how far a budget can be passed.

## What is real and what is simulated

**Real:** the gateway, its keys, limits and cost records, both models, and the crash. The main server is stopped at once, without a warning.

**Simulated:** the three teams and the prices. Running these models costs no money.

There is one gateway here. With several, the counters for speed must be shared, usually in Redis, and the gateway itself needs a backup.

## Cost, data and cleanup

Everything runs on your computer. The keys start with `sk-lab`, are written in the files, and open nothing outside the lab. The database has no password, because nothing outside the lab can reach it.

```sh
sh low-code/lab.sh stop week-21-share
```

The models stay in `low-code/.models/` for next time.

## References

- [LiteLLM: virtual keys](https://docs.litellm.ai/docs/proxy/virtual_keys)
- [LiteLLM: fallbacks and cooldowns](https://docs.litellm.ai/docs/proxy/reliability)
- [LiteLLM: security advisories](https://github.com/BerriAI/litellm/security/advisories)
- [Sigstore: verify a signature](https://docs.sigstore.dev/cosign/verifying/verify/)
