# Find out why GPU pods stay pending

**Week 20: Inference architecture, serving and optimization**

## The problem

The cluster has four free GPUs. A pod that needs four GPUs has been pending for an hour. Another pod runs, but its model crashes because the card is too small. The team is about to buy a fifth GPU node.

A good result explains every pending pod in one line, and shows whether the new node would help before anyone pays for it.

## What you will learn

- Read a scheduler's reasons and match each one to a line in a manifest.
- See how spreading pods breaks up free GPUs, and how packing avoids it.
- Say what a plain GPU count can't ask for, and what Dynamic Resource Allocation adds.
- Turn security review comments into rules that check every manifest.

## Architecture

```mermaid
flowchart LR
  M[Deployments<br/>in YAML] --> O[OPA loads them<br/>as data]
  O --> L[Lint rules]
  O --> F[Filter nodes:<br/>taint, label,<br/>free GPUs, card size]
  N[nodes.csv] --> F
  F -- none left --> P[Pending,<br/>with reasons]
  F --> S[Score:<br/>spread or pack] --> R[Runs on a node]
```

The lab places the same pods three times.

| Setup | How it chooses a node | How it asks for a GPU |
| --- | --- | --- |
| `spread` | The emptiest node that fits | A number of GPUs |
| `pack` | The fullest node that fits | A number of GPUs |
| `pack-by-attributes` | The fullest node that fits | A number of GPUs with enough memory |

**Device plugin or DRA.** With a [device plugin](https://kubernetes.io/docs/concepts/extend-kubernetes/compute-storage-net/device-plugins/), a node reports "4 GPUs" and a pod asks for a number. The scheduler can't see how large a card is, so teams add node labels and hope they stay correct. With [Dynamic Resource Allocation](https://kubernetes.io/docs/concepts/resource-management/dynamic-resource-allocation/), a driver describes each device and a pod claims one by its properties. The third setup imitates that idea. It isn't DRA itself.

Packing isn't always right. It puts more pods on one node, so losing that node hurts more. Spread the copies of one service, and pack the rest.

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [Open Policy Agent](https://www.openpolicyagent.org/docs) | 1.23.3 | Apache-2.0 | Loads the YAML and applies the lint rules |
| [Node.js](https://nodejs.org/docs/latest-v22.x/api/) | 22.24.0 | MIT | The supplied scheduler model |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Reports and checks |

## Set up

You need Docker with Compose v2 and about 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-20-p             # shows what would be downloaded
sh low-code/lab.sh setup week-20-p --download  # downloads it, at most 150 MB
```

Images you already have from another lab are not downloaded again.

## Run it

```sh
sh low-code/lab.sh check week-20-p
```

Nine pods from seven Deployments go to four GPU nodes and one ordinary node. `expected/setups.csv` gives the summary:

| setup | running | pending | on a card too small | idle gpus |
| --- | --- | --- | --- | --- |
| spread | 6 | 3 | 1 | 4 |
| pack | 7 | 2 | 1 | 0 |
| pack-by-attributes | 6 | 3 | 0 | 1 |

In the `spread` setup four GPUs are idle and the four-GPU pod still can't run, because the free GPUs are on different nodes. `pack` runs it. But both of them put `code-model`, which needs a 40 GiB card, on a card with 24 GiB. It would be scheduled, start, and fail while loading.

`expected/pending.csv` has the reason for every waiting pod, and `expected/manifest_problems.csv` has the lint results.

| File | What it is |
| --- | --- |
| `policy/manifests/` | Seven Deployments. The images are invented and cannot be pulled |
| `policy/lint/lint.rego` | Rules for GPU manifests |
| `nodes.csv` | The cluster |
| `settings.json` | The three setups |
| `scheduler.mjs` | Supplied scheduler model |
| `sql/report.sql` | Reports and checks |
| `expected/` | The results you should get |

## Experiments

Edit the files in `low-code/week-20-place-gpu-pods/`, then use `sh low-code/lab.sh run week-20-p` to see the new results. `git checkout low-code/week-20-place-gpu-pods` puts the originals back.

### 1. Fix one pod and watch another one lose

Copy the `tolerations` block from another manifest into `policy/manifests/forgot-toleration/deployment.yaml` and run the lab.

**Done when:** you can say which pod is now pending in the `pack` setup, and why fixing a mistake in one team's manifest can hurt another team.

### 2. Buy the fifth node

Add the line `gpu-e,4,24,l4,yes` to `nodes.csv`. Predict what happens to `chat-large-1` in each setup before you run it.

**Done when:** you can explain why `spread` still leaves it pending with eight idle GPUs, and what you would tell the person who signs for the node.

### 3. Save the big card for the model that needs it

In `pack-by-attributes`, `code-model` is pending because a small pod took the only 48 GiB card. Give `code-model` the order `"0"` in its annotation, so it is placed first.

**Done when:** `code-model` runs on `gpu-d` in that setup, and you can name a better long-term fix than creating pods in the right order, such as a taint for the large card or a priority class.

### 4. Add a rule

Copy the "image version is not fixed" rule in `lint.rego`. Change it to flag images that don't start with `registry.example/`. Then change one image in a manifest to break the rule.

**Done when:** the new problem appears in `out/manifest_problems.csv` for that Deployment only.

## Failure modes

Each fault replaces prepared files. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-20-p scheduler-forgets-used-gpus
sh low-code/lab.sh break week-20-p scheduler-ignores-taints
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `scheduler-forgets-used-gpus` | GPUs are never marked as used. | The comparison of used and available GPUs on each node. |
| `scheduler-ignores-taints` | Taints have no effect. | The pod that forgot its toleration, which now runs. |

## Verify your work

- `sh low-code/lab.sh check week-20-p` ends with "all checks passed".
- For each pending pod you can point to the line in a manifest or in `nodes.csv` that causes it.
- You can explain fragmentation with the numbers from this lab.
- You can say which of your conclusions need a real cluster before you act on them.

## What is real and what is simulated

**Real:** the Kubernetes YAML, the OPA rules, and the filter and score steps applied to it.

**Simulated:** the cluster and its GPUs. The scheduler is a small model that looks at GPU counts, card memory, labels and taints. It ignores CPU, memory, affinity, priority and preemption, which the real scheduler considers.

The manifests were read by OPA, not accepted by a Kubernetes API server, and nothing was deployed.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All data is made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-20-p
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

### Optional: a real scheduler with pretend nodes

This route was not run when the project was tested. [KWOK](https://kwok.sigs.k8s.io/) adds fake nodes to a local Kubernetes cluster. The real scheduler then places pods on them, although no container starts. Create nodes with `nvidia.com/gpu` in their capacity and the taint from this lab, apply the manifests, and read the reasons with `kubectl describe pod`. Bin-packing needs a [scheduler setting](https://kubernetes.io/docs/concepts/scheduling-eviction/resource-bin-packing/). Delete the cluster afterwards.

On AWS, EKS can add GPU nodes when pods are pending. That needs an account and costs money for every hour a node runs, so finish this lab first.

## References

- [Kubernetes: taints and tolerations](https://kubernetes.io/docs/concepts/scheduling-eviction/taint-and-toleration/)
- [Kubernetes: device plugins](https://kubernetes.io/docs/concepts/extend-kubernetes/compute-storage-net/device-plugins/)
- [Kubernetes: Dynamic Resource Allocation](https://kubernetes.io/docs/concepts/resource-management/dynamic-resource-allocation/)
- [Kubernetes: resource bin packing](https://kubernetes.io/docs/concepts/scheduling-eviction/resource-bin-packing/)
