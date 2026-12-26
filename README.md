# AIMLJourney projects

Hands-on Python projects for every week of the [AIMLJourney](https://aimljourney.com) AI engineering and architecture course. Each one starts from a realistic problem and gives you working code, tests, experiments to run and tasks to complete.

Everything runs on a laptop, offline, without API keys. Where a project imitates something you cannot run at home, such as a GPU cluster, it says so and explains what to measure on the real thing.

## Start here

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git, then:

```bash
git clone https://github.com/vinit-devops/aimljourney-projects.git
cd aimljourney-projects
uv sync
cd projects/week-01-architecture-decision-kit
uv run python -m w01_decision_kit demo
uv run pytest tests
```

uv downloads Python 3.12 if you need it. The first sync uses the network. After that you can work offline.

**Don't write Python?** The [low-code labs](low-code/README.md) cover 30 of the 40 weeks so far, with prepared settings, YAML and SQL. Many also have visual flows.

## How to work through a project

1. Read **The problem** and **Architecture** in the project's README, then run the demo.
2. Compare what you see with the explanation. Read the code in the order the README suggests.
3. Do **Your tasks** on your own branch. Predict each result before you run it, and write down what surprised you.
4. Break it using **Failure modes**, then try a stretch challenge.

Tasks usually change the code, so some tests or the saved demo output may stop matching. That is part of the exercise: decide whether the test or your change is wrong.

## Projects

<!-- index:start -->

| Week | Project | Level | Hours |
| --- | --- | --- | --- |
| 1 | [Choose an AI architecture you can defend](projects/week-01-architecture-decision-kit/README.md)<br>AI architecture and requirements | beginner | 4 to 6 |
| 2 | [Find out where the tokens, seconds and money go](projects/week-02-token-economics-lab/README.md)<br>LLM internals and token economics | intermediate | 6 to 8 |
| 3 | [Compare models on your own cases before you pick one](projects/week-03-model-comparison-harness/README.md)<br>Model APIs, structured outputs and model evaluation | intermediate | 6 to 9 |
| 4 | [Shrink, adapt and verify an open-weight model](projects/week-04-open-weight-model-workbench/README.md)<br>Open-weight models and fine-tuning choice | intermediate | 6 to 9 |
| 5 | [Build document search that survives a crash](projects/week-05-tenant-document-search/README.md)<br>Vector retrieval and ingestion | intermediate | 7 to 10 |
| 6 | [Prove whether hybrid search helps your queries](projects/week-06-hybrid-search-benchmark/README.md)<br>Hybrid retrieval and reranking | intermediate | 7 to 10 |
| 7 | [Build a knowledge base that can't leak across tenants](projects/week-07-tenant-safe-knowledge-base/README.md)<br>Enterprise knowledge controls | advanced | 6 to 9 |
| 8 | [Find out whether graph retrieval really helped](projects/week-08-rag-evaluation-lab/README.md)<br>RAG evaluation and multimodal introduction | intermediate | 5 to 8 |
| 8 | [Read scanned PDFs and prove where each value came from](projects/week-08-document-extraction-provenance/README.md)<br>RAG evaluation and multimodal introduction | advanced | 5 to 8 |
| 9 | [Decide between a workflow and an agent with evidence](projects/week-09-workflow-versus-agent/README.md)<br>Agent patterns and simple execution | intermediate | 5 to 8 |
| 10 | [Kill an agent mid-task and have it finish correctly](projects/week-10-durable-agent-runtime/README.md)<br>Durable agent runtime basics | advanced | 6 to 9 |
| 11 | [Give an assistant the right past, not all of it](projects/week-11-context-and-memory-lab/README.md)<br>Context engineering and advanced memory | advanced | 6 to 9 |
| 12 | [Run an agent team that can't approve itself](projects/week-12-approval-gated-agent-team/README.md)<br>Multi-agent planning and MCP | advanced | 7 to 10 |
| 13 | [Package a skill once and share it across agents](projects/week-13-portable-skills-and-a2a/README.md)<br>Agent skills and protocol interoperability | intermediate | 5 to 8 |
| 13 | [Answer hard questions about an agent's plan](projects/week-13-agent-graph-toolkit/README.md)<br>Agent skills and protocol interoperability | intermediate | 5 to 8 |
| 14 | [Build the harness around a coding agent](projects/week-14-coding-agent-harness/README.md)<br>Harness foundations and repository engineering | advanced | 6 to 9 |
| 15 | [Run a coding agent behind a protected branch](projects/week-15-patch-review-repair-loop/README.md)<br>Coding agent SDLC and long-running tasks | advanced | 6 to 9 |
| 16 | [Build an evaluation gate you can trust](projects/week-16-agent-evaluation-statistics/README.md)<br>Advanced agent evaluations and statistical rigor | advanced | 6 to 9 |
| 17 | [Contain an agent that has been tricked](projects/week-17-tool-sandbox-and-injection-lab/README.md)<br>AI security, sandboxing and identity | advanced | 6 to 9 |
| 18 | [Prove what your model release is made of](projects/week-18-dataset-and-supply-chain-ledger/README.md)<br>AI data provenance, supply chain and governance | intermediate | 5 to 8 |
| 19 | [Trace an agent and explain its incidents](projects/week-19-agent-observability-and-incidents/README.md)<br>Agent observability and AI reliability | advanced | 6 to 9 |
| 20 | [See why a model server slows down under load](projects/week-20-llm-serving-simulator/README.md)<br>Inference architecture, serving and optimization | advanced | 6 to 9 |
| 20 | [Plan GPU inference on EKS before you pay for a node](projects/week-20-eks-gpu-scheduling-planner/README.md)<br>Inference architecture, serving and optimization | advanced | 5 to 8 |
| 21 | [Build an AI gateway that keeps budgets and promises](projects/week-21-ai-gateway/README.md)<br>AI gateway and enterprise platform design | advanced | 7 to 10 |
| 21 | [Scale GPUs on the right signal and find the break-even](projects/week-21-gpu-autoscaling-economics/README.md)<br>AI gateway and enterprise platform design | advanced | 5 to 8 |
| 22 | [Let a model write SQL without trusting its SQL](projects/week-22-read-only-sql-analyst/README.md)<br>Structured-data agents and multimodal capabilities | advanced | 6 to 9 |
| 22 | [Decide when an invoice needs eyes](projects/week-22-invoice-vision-route/README.md)<br>Structured-data agents and multimodal capabilities | intermediate | 5 to 8 |
| 22 | [Operate a model server you can trust](projects/week-22-inference-identity-and-rollout/README.md)<br>Structured-data agents and multimodal capabilities | advanced | 5 to 8 |
| 23 | [Build one thin slice of an AI platform](projects/week-23-enterprise-ai-platform-slice/README.md)<br>Integrated enterprise platform build | advanced | 8 to 12 |
| 24 | [Stop a bad release four different ways](projects/week-24-release-hardening-suite/README.md)<br>Resilience and platform hardening | advanced | 6 to 10 |
| 24 | [Speak to two clouds through one contract](projects/week-24-cloud-ai-contract-adapters/README.md)<br>Resilience and platform hardening | advanced | 5 to 8 |
| 25 | [Defend five AI system designs with numbers](projects/week-25-architecture-case-reviews/README.md)<br>Principal-level system design and interviews | advanced | 7 to 10 |
| 25 | [Coding kata with AI-system themes](projects/week-25-interview-coding-kata/README.md)<br>Principal-level system design and interviews | advanced | 8 to 14 |
| 26 | [An AI roadmap that changes when evidence arrives](projects/week-26-ai-strategy-and-roi-model/README.md)<br>Leadership, portfolio and roadmap defence | advanced | 6 to 9 |
| 26 | [Agent search that respects who is asking](projects/week-26-agent-search-identity-contracts/README.md)<br>Leadership, portfolio and roadmap defence | advanced | 6 to 9 |
| 27 | [Find out why a streaming AI server is slow](projects/week-27-inference-performance-lab/README.md)<br>Inference integration & Python performance | advanced | 6 to 9 |
| 28 | [Write an AI product RFC that can be tested](projects/week-28-ai-product-rfc-kit/README.md)<br>Product requirements and architecture framing | advanced | 5 to 8 |
| 29 | [Build a job API and predict when it will fill up](projects/week-29-capacity-and-job-api/README.md)<br>Capacity and API design | advanced | 6 to 9 |
| 30 | [Keep search, vectors and the database telling the same story](projects/week-30-enterprise-data-architecture/README.md)<br>Data architecture and enterprise retrieval | advanced | 7 to 10 |
| 31 | [Process orders once when messages arrive twice, late or never](projects/week-31-event-driven-order-processor/README.md)<br>Messaging and workflow correctness | advanced | 7 to 10 |
| 32 | [Break a shared assistant and see which protections hold](projects/week-32-multi-tenant-reliability-lab/README.md)<br>Reliability at multi-tenant scale | advanced | 6 to 9 |
| 33 | [Attack your own agent platform until the threat model is true](projects/week-33-trusted-control-plane/README.md)<br>Threat modeling and trusted control plane | advanced | 7 to 10 |
| 34 | [Stream agent events that survive a lost connection](projects/week-34-replayable-agent-event-stream/README.md)<br>Real-time agent events and observability | advanced | 6 to 9 |
| 35 | [Improve search ranking and prove it on new queries](projects/week-35-ranking-and-recommendation-lab/README.md)<br>Search/recommendation design interviews | intermediate | 6 to 9 |
| 36 | [Merge edits, read images and tones, and delete for good](projects/week-36-collaborative-content-pipeline/README.md)<br>Collaboration and multimedia product systems | advanced | 7 to 10 |
| 37 | [Pay once, approve changes, and notice an edited log](projects/week-37-tamper-evident-change-approvals/README.md)<br>Payments, auditability, change management | advanced | 6 to 9 |
| 38 | [Migrate a platform and let evidence decide](projects/week-38-platform-migration-experiment/README.md)<br>Migration and continual improvement strategy | advanced | 7 to 10 |
| 39 | [Decide whether an agent platform may be released](projects/week-39-capstone-release-review/README.md)<br>Principal engineer capstone defense | advanced | 8 to 12 |
| 40 | [Defend an architecture with evidence, not opinions](projects/week-40-provider-neutral-architecture-board/README.md)<br>Provider-neutral architecture defense and customer delivery | advanced | 7 to 10 |
| 40 | [Deliver a customer pilot and hand it over](projects/week-40-customer-pilot-delivery/README.md)<br>Provider-neutral architecture defense and customer delivery | advanced | 7 to 10 |

<!-- index:end -->

## Check everything

```bash
sh tools/check.sh
```

This runs formatting, linting, type checks, every documented command, the saved demo outputs and all tests. [CONTRIBUTING.md](CONTRIBUTING.md) describes what each project must contain.

## Data, cost and safety

All data here is invented. The projects do not create cloud resources. Some describe an optional model or cloud integration, with its cost and what data it would send. Read that section before you try one. Security projects teach defensive testing against the code in this repository only.
