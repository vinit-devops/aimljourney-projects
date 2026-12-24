# Week 21: Scale GPUs on the right signal and find the break-even

**Level:** advanced · **Time:** 5 to 8 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A company runs its own language model for document questions. Most of the day two GPUs are enough. Then a department uploads long contracts, everyone waits, and the autoscaler does nothing. The dashboard shows the processors at 20%, so on paper all is well.

Finance has a second question. The team was allowed to host the model because it would be cheaper than a managed API. Is it? The hourly price of a GPU looks low until you count idle hours, slow starts, failed answers and the people on call.

You'll simulate three hours with a rush, compare signals and buying strategies, and end with a volume in requests per month instead of an opinion.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Scaling signals | Explain why processor load misses a full GPU | `scaler.py`, `simulate.py` |
| Autoscaler behavior | Work out the next replica count by hand | `scaler.py` |
| Cold starts | Put a number on each minute of starting time | `fleet.py` |
| Buying capacity | Compare on-demand, mixed spot and shared GPUs | `fleet.py` |
| Break-even | Find the volume at which self-hosting pays | `economics.py` |

A **replica** is one running copy of the model server. A **cold start** is the time from asking for a replica until it can answer: finding a machine, pulling the image, loading the weights. **Spot** machines are spare capacity at a lower price, which the cloud can take back after a short warning. **Tokens in flight** are all prompt and answer tokens of the requests being worked on, and they fill the memory of the GPU.

Read the files in this order: `assumptions.py`, `traffic.py`, `scaler.py`, `fleet.py`, `simulate.py`, `economics.py`.

## Architecture

```mermaid
flowchart LR
  traffic[traffic.py<br>quiet, rush, long documents] --> queue[Waiting requests]
  queue --> fleet[fleet.py<br>replicas with memory,<br>compute, price, cold start]
  fleet -->|cpu, queue or tokens| scaler[scaler.py<br>Kubernetes formula]
  queue --> scaler
  scaler -->|replica count| fleet
  fleet --> result[simulate.py<br>good, slow, gave up, cost]
  result --> economics[economics.py<br>against a managed API]
  assumptions[assumptions.json<br>all invented numbers] --> fleet
  assumptions --> economics
```

Every two simulated seconds, requests arrive, enter a replica with free memory, make progress or give up. Every 15 seconds the scaler looks at one signal and decides how many replicas it wants. New ones take four minutes to become useful and cost money from the first second.

## Design decisions and trade-offs

**Tokens in flight as the main signal.** A long contract takes as much memory as ten short questions. Counting tokens shows that before a queue forms. The queue length is easier to get and always meaningful, but it reports a problem that users already feel. Processor load describes the wrong device.

**The real formula, simplified inputs.** The scaler uses the rule from the Kubernetes Horizontal Pod Autoscaler: desired replicas are the total signal divided by the target, rounded up, with a tolerance of 10%. Scaling down waits five minutes. Real metrics arrive late and with gaps, which this simulation leaves out.

**Price per good answer.** A good answer started within ten seconds. Slow ones and users who gave up still cost GPU time, so they raise the price of the good ones. A strategy with fewer than 95% good answers isn't compared at all, because a cheap service that fails isn't a bargain.

**Half of the minimum stays on demand.** The mixed strategy buys everything above that as spot capacity. If all spot machines disappear at once, something still answers. A service with no patience for interruptions should keep more on demand.

**A managed price you can argue with.** The managed API is modelled as a price per token and an assumed success rate, without any delay of its own. That flatters it. Real ones have rate limits and slow moments, and you should measure them.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-21-gpu-autoscaling-economics
```

## Run it

```bash
uv run python -m w21_autoscaling demo
```

All of this is simulated, with example prices. The full output is in [expected/demo.txt](expected/demo.txt). It begins with the signals:

```text
                         good   slow  gave up  cut off  wait p95  peak   GPU $  $/1k good
cpu                     70.2%   2541      718        0       30s     2   15.01       1.95
queue                   87.2%   1197      200        0       27s    15   28.94       3.03
tokens                  96.2%    397       19        0        2s    11   25.52       2.42
```

With the processor signal, the fleet stays at two replicas for three hours while 718 users give up. It also has the lowest cost per good answer. Read that twice: the cheapest row is the worst service, which is why the reliability limit exists.

The queue signal reacts late, then sees a long queue and orders too much. It ends up with more replicas than the token signal, a higher bill and fewer good answers.

The last section is the one for finance:

```text
  on-demand    $1.67 against $1.22 per 1,000: never pays off
  mixed spot   $0.95 against $1.22 per 1,000: pays off from 21.9 million requests a month
  shared GPU   not comparable, only 94.8% good answers
```

The high traffic level is 6 requests per second, or about 16 million a month. Even that is below the break-even. The difference per request has to pay for $6,000 of operations first.

Now change one thing at a time:

```bash
uv run python -m w21_autoscaling signals --signal cpu --target 0.3
uv run python -m w21_autoscaling signals --minimum 4
uv run python -m w21_autoscaling coldstart --seconds 0,60,300,900
uv run python -m w21_autoscaling strategies --level high --interruptions 6
uv run python -m w21_autoscaling breakeven --operations 2000
```

## Your tasks

### 1. Rescue the processor signal

Somebody will suggest lowering the target instead of changing the signal. Predict which target makes `cpu` work, then search with `signals --signal cpu --target`. Watch the peak and the cost as well as the good answers.

**Done when:** you have results for at least five targets, and can explain with the constants `CPU_IDLE` and `CPU_BUSY` why 0.3 does nothing, and why a target at or below the idle load would buy replicas up to the limit.

### 2. Compare reserve with speed

You have a budget for one improvement: two more GPUs that always run, or a cold start of 60 instead of 240 seconds. Predict which gives more good answers, then measure both on five seeds.

**Done when:** you have a table with good answers and cost for both options and five seeds, and a recommendation that names its price per extra good answer.

### 3. Scale before the rush

The rush starts at minute 60 every day. Add a schedule to the scaler that raises the minimum ten minutes earlier and lowers it after the rush.

**Done when:** a new test shows more good answers than the plain token signal at a cost at most 10% higher, or you can show with numbers why that isn't possible.

### 4. Fix the overshoot

With the token signal, the backlog itself asks for more replicas, and they arrive when it is almost gone. Add a limit on how many replicas may be added per minute, as Kubernetes allows. Predict its effect on cost and on waiting.

**Done when:** you have compared at least three limits at the `high` level and found one that lowers the bill while keeping 95% good answers, or evidence that none does.

### 5. Argue with the break-even

Replace three numbers in a copy of `assumptions.json` with ones you can defend: a managed price, a GPU price and the monthly cost of operations. Write down where each comes from. `load_assumptions` accepts a path, so add an option to the command line.

**Done when:** `breakeven` runs with your file, and you can name the number that moves the result most when you change it by 20%.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| The scaler watches the wrong device | `signals`, first row | A signal that describes GPU memory or waiting work |
| New replicas arrive after the rush | `coldstart --seconds 900` | Reserve, faster starts, or scaling on a schedule |
| A metric without a ceiling buys the whole region | `signals --signal tokens --target 0.3` | `maximum_gpus`, 40 here. The bill still reaches $300 |
| Spot machines vanish during the rush | `strategies --level high --interruptions 6` | A share on demand, and a warning that starts draining |
| An answer takes longer than the warning | `test_answers_longer_than_the_notice_are_cut_off` | Nothing here. Limit the answer length, or keep such work off spot |
| A long prompt doesn't fit a shared GPU | `test_shared_gpu_halves_the_smallest_step_and_refuses_large_requests` | The simulator refuses it instead of queueing it forever |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-21-gpu` also runs every command above and compares the demo with the saved output.

One of the tests checks that every request ends in exactly one way: good, slow, given up or cut off. Keep it passing while you work on the tasks. It is easy to lose a request at the edge of a time step and never notice.

The simulation assumes that machines are always available after the cold start, that spot interruptions are independent, and that sharing a GPU costs 10% of its speed. Real interruptions often hit many machines of one type together. Measure your own cold start and cost before you use any result in a budget.

## Stretch challenges

- Let spot interruptions arrive in groups, and find how many on-demand GPUs keep 95% good answers.
- Send requests that would wait too long to the managed API. Compare the cost of this mixture with the cost of a larger reserve.
- Scale to zero at the low level, and decide who pays for the first request of the morning.
- Add a second model that competes for the same GPUs.

## Optional integrations

None needed. In a real cluster, KEDA can feed a queue length or a Prometheus metric from the model server to the autoscaler, and Karpenter can buy the machines. Trying that means paying for GPU nodes by the hour, including while they start and while you forget them.

## References

- [Kubernetes: Horizontal Pod Autoscaling](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/) for the formula, the tolerance and the scale-down window
- [KEDA: concepts](https://keda.sh/docs/latest/concepts/) on scaling by external signals
- [Amazon EC2: Spot interruption notices](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/spot-instance-termination-notices.html), the source of the two-minute warning
- [Karpenter: disruption](https://karpenter.sh/docs/concepts/disruption/)
- AIMLJourney: [Autoscaling inference on EKS](https://aimljourney.com/read/w21-eks-inference-autoscaling) and [GPU economics](https://aimljourney.com/read/w20-gpu-economics)
