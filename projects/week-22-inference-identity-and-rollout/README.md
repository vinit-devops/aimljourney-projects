# Week 22: Operate a model server you can trust

**Level:** advanced · **Time:** 5 to 8 hours · **Needs:** Python 3.12 and uv. No cloud account and no cluster

## The problem

A platform team runs model servers for several product teams on Kubernetes. Each server downloads its weights from an object store at startup. Three questions keep coming up:

- Can the chat team's server read the embedding team's weights, or overwrite its own?
- The new version looked fine on Friday. Would anything have stopped it if it hadn't been?
- A node died and capacity dropped for seven minutes. Wasn't the disruption budget supposed to prevent that?

People usually answer these by trying things on a live cluster. You'll answer them with small evaluators you can read in one sitting, using real manifests as input and no cloud at all.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Workload identity | Share one role between teams without sharing their files | `access.py` |
| IAM evaluation | Predict a decision from denies, allows, wildcards and conditions | `iam.py` |
| Network policies | Work out which rule blocks a connection | `network.py` |
| Canary rollouts | Turn health, errors, latency and GPU memory into one decision | `rollout.py` |
| Recovery | Say what a disruption budget covers and what it doesn't | `cluster.py` |

Read them in that order, next to `fixtures/account.json`.

## Architecture

```mermaid
flowchart LR
  subgraph access[Can this pod load the model?]
    pod[Pod] --> identity{Association for this<br>service account?}
    identity --> agent{Network path to<br>the identity agent?}
    agent --> storage{Network path to<br>the object store?}
    storage --> iam{IAM: role policy and<br>bucket policy}
  end
  iam -->|allowed| serve[Model server starts]
  serve --> canary[rollout.py<br>5, 25, 50, 100 percent]
  canary -->|worse| back[Roll back]
  serve --> fleet[cluster.py<br>crash, lost node, drain]
```

**Identity.** EKS Pod Identity connects a namespace and service account to an IAM role. An agent on each node hands the pod short-lived credentials, and the session carries tags such as `kubernetes-namespace`. The policy in this project uses that tag as a folder name, so one role serves every team and each team sees only its own folder.

## Design decisions and trade-offs

**Refuse what we don't support.** The evaluator knows a subset: `Effect`, `Action`, `Resource`, `Principal`, three string conditions, `*` and `?`, and the `aws:PrincipalTag` variable. A policy with `NotAction` or an IP condition is rejected at load time. Ignoring an unknown part of a deny would be far worse than an error.

**Return the reason, not only the answer.** "Denied" sends people to widen a policy at random. "Explicit deny: NobodyReadsQuarantine" or "egress blocked: no rule in embed-egress matches" tells them where to look.

**Write down the intended answer.** Every access case records what the team wants. The tool reports differences, so it catches accidental denials as well as accidental access.

**Check cheap certainties first.** Failed health checks and full GPU memory need no statistics. Errors do. The controller asks for both a meaningful increase (half a point) and an unlikely one (a z score over 2.33), because at 5% traffic a few unlucky requests can double the error rate.

**Too little evidence is not a pass.** A quiet canary holds, and after three holds it's rolled back. Some teams would rather extend the window. That fits low-traffic services, as long as somebody is told.

**One role with tags, or one role per team?** Tags mean less to maintain. Separate roles make a mistake in one policy hurt one team. If teams have different owners or very different rights, choose separate roles.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-22-inference-identity-and-rollout
```

## Run it

```bash
uv run python -m w22_eks_operations demo
```

The full output is in [expected/demo.txt](expected/demo.txt). Start with the last lines of the access table:

```text
publisher-quarantine      deny     permission  explicit deny: NobodyReadsQuarantine
embed-reads-own           deny     agent       egress blocked: no rule in embed-egress matches
Differs from what the team intended: 1
```

The embedding server has a correct role and still can't start. Its network policy allows the object store and forgets the identity agent at 169.254.170.23. In real life this looks like an IAM problem, and people lose hours in the wrong file. Task 1 is to fix it.

Of the six candidate versions, three are rolled back in the first window. `v2-leak` and `v2-subtle` get through, and neither is good. Look closer:

```bash
uv run python -m w22_eks_operations access
uv run python -m w22_eks_operations rollout v2-leak --bake 4
uv run python -m w22_eks_operations incident node-loss --eviction-seconds 60
uv run python -m w22_eks_operations incident drain --min-available 4
```

`access` exits with status 1 while any decision differs from the intent, so you can use it in CI. With four healthy windows per step instead of two, the memory leak is caught at 50% traffic.

The incident runs answer the third question. A planned drain never goes below three serving pods, because evictions respect the budget. A lost node takes two pods at once and leaves the service short for 420 simulated seconds. Giving up on the node after 60 seconds instead of 300 cuts that to 180.

**What is simulated.** Traffic, latency, GPU memory and cluster time are generated from `fixtures/versions.json` and the plan in `cluster.py`. None of it is measured. The access decisions are real evaluations of the documents in `fixtures/account.json`, by this project's evaluator and not by AWS.

## Your tasks

### 1. Fix the embedding server without opening the door

Change `fixtures/account.json` so `embed-reads-own` succeeds. Allow the one address and port the agent needs. Then add an access case or test that shows the node metadata address, 169.254.169.254, is still blocked for that pod.

**Done when:** `access` exits with 0, the intended decision for every other case is unchanged, and the metadata test passes.

### 2. Break isolation, then notice

Predict which cases change if you replace `${aws:PrincipalTag/kubernetes-namespace}` with `*` in `ReadOwnModels`. Run `access` and compare.

**Done when:** you can name each case that changed and explain why `chat-reads-quarantine` did not.

### 3. Catch the leak sooner

A longer bake finds `v2-leak` and slows every good release. Add a trend check to `rollout.py`: estimate memory growth per window from the windows so far and roll back if the limit would be crossed within a horizon you choose.

**Done when:** `v2-leak` is rolled back with `bake_windows=2`, `v2-good` is still released for ten different seeds, and both facts are tests.

### 4. Measure your false alarms

Run `v2-good` and `v2-subtle` through `roll_out` with 200 seeds each. `v2-subtle` has 1.3% errors against 1.0%. Predict both rollback rates first. Then change `max_error_increase` and `max_z` and measure again.

**Done when:** you have a small table of settings against the two rates, and one sentence on what a wrong rollback costs you compared with a missed one.

### 5. Plan capacity for one lost node

Use the `incident` command with `--replicas`, `--nodes` and `--eviction-seconds` to find the smallest fleet that never drops below three serving pods when the busiest node dies.

**Done when:** you can state the extra GPUs it needs, and why adding replicas without spreading them might not help.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| A pod in another namespace copies the service account name | `copycat-in-other-team` | The association includes the namespace |
| A tag value contains `*` | `test_a_wildcard_inside_a_tag_is_only_text` | Tag values are escaped before matching |
| A tight network policy forgets the identity agent | `embed-reads-own` | The trace names the blocked step |
| A slow leak outlives the canary | `rollout v2-leak --bake 2` | A longer bake, or task 3 |
| A small regression looks like noise | `rollout v2-subtle` | Nothing here. More traffic, or an offline evaluation |
| The budget equals the replica count | `incident drain --min-available 4` | The report says no eviction is allowed |
| A node disappears | `incident node-loss` | Spare capacity. A budget covers only voluntary evictions |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-22-inference` runs the tests, the commands and the demo comparison. After task 1, change the expected exit code of `access` in `project.json` to 0 and update the test that documents the misconfiguration.

Property tests check that a deny wins in any order, that nothing is allowed without an allow, and that a drain never breaks its budget for any fleet shape they try.

## Stretch challenges

- Add permissions boundaries, where an action needs an allow in both documents.
- Report unused permissions: statements no access case ever needed.
- Fail two nodes at once and find the fleet that survives.
- Compare the canary with fresh pods of the stable version, so both have cold caches.

## Optional integrations

None needed, and nothing here touches AWS. If you already have an account, the [IAM policy simulator](https://docs.aws.amazon.com/IAM/latest/UserGuide/access_policies_testing-policies.html) can check the same questions against the real rules. Use invented names. An EKS cluster and GPU nodes cost money for every hour they exist, so don't create them for this project.

Real clusters add rules this model leaves out. Organization policies, permissions boundaries, session policies and key policies can all deny. AWS has more condition operators and finer rules for wildcards in ARNs. NetworkPolicy only works if the cluster's network plugin enforces it, and plugins differ on traffic to the node itself. Rollouts are normally handled by a tool such as Argo Rollouts.

## References

- [IAM policy evaluation logic](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_evaluation-logic.html)
- [EKS Pod Identity](https://docs.aws.amazon.com/eks/latest/userguide/pod-identities.html) and its [session tags](https://docs.aws.amazon.com/eks/latest/userguide/pod-id-abac.html)
- [Kubernetes network policies](https://kubernetes.io/docs/concepts/services-networking/network-policies/)
- [Kubernetes disruptions and budgets](https://kubernetes.io/docs/concepts/workloads/pods/disruptions/)
- AIMLJourney: [EKS Pod Identity and day 2](https://aimljourney.com/read/w22-eks-pod-identity-and-day2) and [failure recovery](https://aimljourney.com/read/w24-failure-recovery)
