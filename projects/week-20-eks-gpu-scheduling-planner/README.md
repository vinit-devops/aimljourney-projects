# Week 20: Plan GPU inference on EKS before you pay for a node

**Level:** advanced · **Time:** 5 to 8 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A platform team moves a chat model onto Amazon EKS, the managed Kubernetes service from AWS. They apply a Deployment and nothing starts. The pods say `Pending`. One person adds a bigger node, which doesn't help. Another copies a manifest from a blog post, and now the container runs as root with full access to the host.

GPU nodes are expensive, so learning by trial on a live cluster costs money. Most of these mistakes can be found on paper first. Does the model fit the card? Will the pod be allowed onto the node? Is the GPU handed out by a count or by a description? Does the manifest give away more than it should?

You'll work with a small scheduler, a node planner, a manifest generator and a linter. None of them ever contacts a cluster or an AWS account.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| GPU scheduling | Read a pending pod as a list of nodes with reasons | `scheduler.py` |
| Bin-packing | Show how spreading small pods can block a large one | `scheduler.py` |
| Buying nodes | Choose instance types for pending pods, within a limit | `provision.py` |
| Device plugin and DRA | Say what each can express and when each is available | `capabilities.py`, `manifest.py` |
| Secure manifests | Generate a hardened vLLM Deployment and catch careless ones | `manifest.py`, `lint.py` |

Some words first. A **taint** is a mark on a node that keeps pods away, and a **toleration** lets a pod ignore it. The **device plugin** tells Kubernetes how many GPUs a node has, as a plain number. **Dynamic Resource Allocation** (DRA) publishes a description of each GPU instead, and a pod asks for one with a **ResourceClaim**. **Karpenter** watches for pending pods and starts machines for them. **EKS Auto Mode** is AWS running that machinery for you.

Read the files in this order: `cluster.py`, `scheduler.py`, `provision.py`, `manifest.py`, `lint.py`, `capabilities.py`.

## Architecture

```mermaid
flowchart LR
  model[Model size<br>and replicas] --> manifest[manifest.py<br>Deployment as JSON]
  matrix[capabilities.json<br>what AWS documents] --> manifest
  manifest --> lint[lint.py<br>security, GPU, operations]
  manifest --> pods[pods_from<br>read the JSON back]
  cluster[cluster.json<br>invented nodes] --> scheduler[scheduler.py<br>filter, then score]
  pods --> scheduler
  scheduler -->|pending| provision[provision.py<br>choose nodes to buy]
  types[instance-types.json<br>example prices] --> provision
```

The planner doesn't trust its own generator. It parses the finished JSON back into pods, so a wrong label or a missing toleration in the manifest shows up as a pod that can't be placed.

## Design decisions and trade-offs

**Filter, then score.** The real scheduler works in these two phases too. Filtering answers "may it run here?" and gives you the reasons. Scoring answers "which of the allowed nodes is best?". Keeping them apart means no preference can ever override a rule.

**Pack GPU pods tightly.** Spreading is a fine default for web servers. With GPUs it leaves one free card here and two there, and a pod that needs four cards on one node fits nowhere. The cost of packing is that losing one node hurts more. The zone rule in the generated manifest limits that damage.

**JSON instead of YAML.** `kubectl` accepts both. JSON is in the standard library and has no surprises with indentation or with `no` being read as a boolean. People prefer to read YAML, so convert it if a team will maintain the file by hand.

**Capabilities are data with a source.** Whether DRA works with Auto Mode depends on the Kubernetes version, and the answer has changed over time. The rows were copied from AWS documentation, name the page, and carry a snapshot month. Treat every row as a claim to verify, not as current truth.

**A strict zone rule.** `DoNotSchedule` keeps replicas balanced between zones, and leaves a pod pending when one zone has no GPU capacity. `ScheduleAnyway` does the opposite. Choose by asking which is worse for you: fewer replicas, or all of them in one zone.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-20-eks-gpu-scheduling-planner
```

## Run it

```bash
uv run python -m w20_eks_gpu demo
```

The full output is in [expected/demo.txt](expected/demo.txt). It starts with the same three pods placed in two ways:

```text
 spread
  embed-1 -> gpu-a
  embed-2 -> gpu-b
  reranker: 0/4 nodes are available: 2 Insufficient cpu, 2 Insufficient memory, 4 Insufficient nvidia.com/gpu
 binpack
  embed-1 -> gpu-a
  embed-2 -> gpu-a
  reranker -> gpu-b
```

In the first case, six of the eight cards on `gpu-a` and `gpu-b` are free and the four-card pod still can't run. The wording imitates a `FailedScheduling` event. One node can appear under several reasons, so the counts can add up to more than the number of nodes.

Section 2 has one pod per typical mistake. Notice `too-big-claim`: with DRA, the scheduler can say that no device has enough memory. With a plain count, the pod would start on a card that is too small and crash while loading.

Now try the parts one at a time:

```bash
uv run python -m w20_eks_gpu place --strategy spread
uv run python -m w20_eks_gpu capabilities --kubernetes 1.34
uv run python -m w20_eks_gpu manifest --compute karpenter --devices dra
uv run python -m w20_eks_gpu provision --replicas 6 --weights-gib 8 --cache-gib 8
uv run python -m w20_eks_gpu lint fixtures/unsafe-deployment.json
```

The last command finds 15 problems and exits with status 1, so you could use it in a build pipeline.

## Your tasks

### 1. Price the zone rule

Predict how the bill changes for a model that needs two GPUs per replica when you go from one replica to two. Then run `provision --weights-gib 50 --gpus 2` with `--replicas 1`, `2`, `3` and `4`.

**Done when:** you have a table with the hourly price and the number of idle GPUs for each replica count, and can say why two replicas cost as much as four.

### 2. Fix a pending pod in two ways

Copy `fixtures/pods.json` and repair `forgot-toleration` and `memory-hog`. For one of them, a large enough node would have helped, though the example list has none that big. For the other, no node would ever have helped.

**Done when:** `place --pods` with your file places both pods, and you've written down which of the two mistakes Karpenter could have solved with a larger instance type.

### 3. Add a lint rule for volumes and zones

A model server that mounts its weights from a volume in one zone can't start in another. Add a rule that warns when a Deployment uses a `persistentVolumeClaim` together with a zone spread. The linter can't see the volume type, so think about how to word the message.

**Done when:** a new test shows the warning on the generated manifest, and you've decided how `test_generated_manifest_is_clean_and_schedulable_on_new_nodes` should change without weakening it.

### 4. Measure fragmentation

Generate 200 random lists of 12 pods that need one, two or four GPUs. Place each list with both strategies on a cluster of four nodes with four GPUs each. First predict the difference in GPUs left idle while at least one pod is pending.

**Done when:** you can report the average idle GPUs for both strategies with the number of trials, and one list for which spreading did better, or evidence that you found none.

### 5. Verify the capability table

Open the source link of every row in `capabilities.json` and compare. Correct whatever has changed and update the snapshot.

**Done when:** each row matches its source today, and `test_capability_depends_on_the_version_as_a_number` still passes or has been updated with the new version numbers.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Free GPUs, but no room for a large pod | `place --strategy spread` | Bin-packing, or a separate node group for large pods |
| A new node doesn't help | Task 2 | The planner prints why each type was refused |
| The model needs more memory than the card has | `provision --weights-gib 60` | The planner stops before anything is scheduled |
| Device plugin and DRA manage the same card | Mixing both on one node, which AWS warns can oversubscribe GPUs silently | One device manager per node in the model, and a lint rule for pods that ask both ways |
| Scaling without a limit | `provision --replicas 20 --max-gpus 100` | A NodePool limit, 8 GPUs here |
| The API is newer than the cluster | `manifest --devices dra --kubernetes 1.35` | The capability check refuses to generate it |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-20-eks` also runs every command above and compares the demo with the saved output.

A clean result here is necessary, not sufficient. The scheduler model leaves out preemption, pod affinity, image locality, volume zones, init containers and most scoring plugins. The planner ignores spot prices, capacity shortages and consolidation. The generated manifest has never been applied to a cluster. Its image digest is all zeros, so it can't start until you choose an image. Test the security settings with the image you pick, because some images expect to run as root.

## Stretch challenges

- Add a rolling update. With `maxSurge: 1`, how many extra GPUs do you need, and what happens at the NodePool limit?
- Add priorities and preemption, so that a chat pod can push out a batch job.
- Model time-slicing, where one card is advertised as several. Show how the linter could warn that this gives no memory isolation.
- Generate the NodePool as well, with a taint, a GPU limit and a disruption budget.

## Optional integrations

**kubectl, client-side.** Save the output of the `manifest` command and run `kubectl apply --dry-run=client -f` on it. This is free and creates nothing. It may still contact the cluster in your current context to look up resource types, so check which context is active.

Applying the manifest for real starts GPU machines that are billed until you remove them. This project doesn't need that.

## References

- [Amazon EKS: NVIDIA DRA driver and device plugin](https://docs.aws.amazon.com/eks/latest/userguide/device-management-nvidia-dra-device-plugin.html)
- [Amazon EKS: accelerated workloads in Auto Mode](https://docs.aws.amazon.com/eks/latest/userguide/auto-accelerated.html)
- [Kubernetes: Dynamic Resource Allocation](https://kubernetes.io/docs/concepts/resource-management/dynamic-resource-allocation/)
- [Kubernetes: Pod Security Standards](https://kubernetes.io/docs/concepts/security/pod-security-standards/), the source of most security rules in `lint.py`
- [Karpenter: NodePools](https://karpenter.sh/docs/concepts/nodepools/)
- AIMLJourney: [GPUs on Kubernetes (EKS)](https://aimljourney.com/read/w20-eks-gpu-foundations) and [Serving models with vLLM](https://aimljourney.com/read/w20-vllm-serving)
