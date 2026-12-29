# AI engineering labs without Python

Labs for the same course as the [Python projects](../README.md), for people who know cloud, DevOps, data or automation and don't write Python. You build with visual flows, prepared settings, YAML and SQL. The hard ideas stay: you still measure, break things and defend a decision.

Each lab has a real problem, files you can import, synthetic data, the results you should get, faults to inject and at least four experiments.

## Start

You need Docker with Compose v2. Run these from the repository root:

```sh
sh low-code/lab.sh list                      # the labs
sh low-code/lab.sh setup week-03-compare             # what it would download, and how big
sh low-code/lab.sh setup week-03-compare --download  # download it
sh low-code/lab.sh check week-03-compare             # run it and compare with the expected results
sh low-code/lab.sh break week-03-compare             # inject faults and see which checks catch them
sh low-code/lab.sh open week-03-compare              # open the flow in the n8n editor
sh low-code/lab.sh stop week-03-compare              # remove its containers and scratch files
```

Labs share a few images, so later weeks download little or nothing. Only `setup --download` downloads anything.

## How to read the labels

- **You write** says how much you type. *Visual* means nothing. *Configure* means you edit settings, YAML or SQL that already work. Optional code extensions are never needed to finish.
- **Runs on** says what you need. Every lab has a core that runs on your computer. Labs marked AWS or Kubernetes add a route that needs an account, which can cost money, or a cluster.
- `evidence.json` in each lab records what was really run, when, and with which images. Routes nobody ran are listed under `not_run` in `project.json`. If the files change, the evidence stops counting until the lab is run again.

## Labs

<!-- index:start -->

51 labs for 40 of the 40 weeks. 19 have a visual n8n flow.

| Week | Lab | Tools | You write | Runs on |
| --- | --- | --- | --- | --- |
| 1 | [Defend an AI architecture with evidence](week-01-defend-an-architecture/README.md)<br>AI architecture and requirements | n8n, Mockoon, DuckDB, Structurizr | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 2 | [See where the tokens, seconds and money go](week-02-stream-tokens-and-costs/README.md)<br>LLM internals and token economics | Node.js (supplied programs), DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 2 | [Run a real assistant without the internet](week-02-run-an-offline-assistant/README.md)<br>LLM internals and token economics | llama.cpp, curl | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 3 | [Put three model providers behind one contract](week-03-compare-model-providers/README.md)<br>Model APIs, structured outputs and model evaluation | n8n, Mockoon, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 3 | [Test two models and two prompts like software](week-03-test-models-like-software/README.md)<br>Model APIs, structured outputs and model evaluation | promptfoo, llama.cpp | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 4 | [Shrink a model, adapt it, or look it up](week-04-shrink-adapt-or-look-up/README.md)<br>Open-weight models and fine-tuning choice | DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 4 | [Shrink a real model and find what it lost](week-04-shrink-a-real-model/README.md)<br>Open-weight models and fine-tuning choice | ONNX Runtime | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 5 | [Load a vector database that survives a crash](week-05-crash-safe-vector-ingest/README.md)<br>Vector retrieval and ingestion | n8n, Qdrant, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 5 | [Build a visual ETL job you can run twice](week-05-glue-studio-visual-etl/README.md)<br>Vector retrieval and ingestion | DuckDB, AWS Glue Studio, Amazon Athena | Configure: edit prepared settings, YAML or SQL | Your computer (Docker)<br>AWS account, charges possible |
| 6 | [Prove whether hybrid search helps your questions](week-06-does-hybrid-search-help/README.md)<br>Hybrid retrieval and reranking | OpenSearch, n8n, Mockoon, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 7 | [Build a knowledge base that forgets on request](week-07-knowledge-base-that-forgets/README.md)<br>Enterprise knowledge controls | n8n, Open Policy Agent, Qdrant, PostgreSQL, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 8 | [Grade the grader before you trust a release](week-08-grade-the-grader/README.md)<br>RAG evaluation and multimodal introduction | n8n, Mockoon, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 9 | [Run a refund desk as a workflow, an agent and a router](week-09-refund-desk/README.md)<br>Agent patterns and simple execution | n8n, Mockoon, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 10 | [Finish every order after killing the worker](week-10-kill-safe-orders/README.md)<br>Durable agent runtime basics | PostgreSQL, DuckDB, Node.js (supplied programs) | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 11 | [Give an assistant the right part of the past](week-11-give-the-right-past/README.md)<br>Context engineering and advanced memory | n8n, Qdrant, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 12 | [Build an agent team that cannot approve itself](week-12-team-that-cannot-approve-itself/README.md)<br>Multi-agent planning and MCP | n8n, Model Context Protocol, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 13 | [Package a skill and offer it over MCP and A2A](week-13-package-a-skill/README.md)<br>Agent skills and protocol interoperability | Agent Skills, n8n, Model Context Protocol, Agent2Agent protocol, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 13 | [Check an agent's plan before it runs](week-13-check-an-agent-plan/README.md)<br>Agent skills and protocol interoperability | DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 14 | [Build a harness around a coding agent](week-14-harness-for-a-coding-agent/README.md)<br>Harness foundations and repository engineering | Open Policy Agent, Node.js, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 15 | [Merge only what was approved, even after a crash](week-15-merge-only-what-was-approved/README.md)<br>Coding agent SDLC and long-running tasks | n8n, Git, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 16 | [Build a release gate that can say "we don't know"](week-16-release-gate/README.md)<br>Advanced agent evaluations and statistical rigor | DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 17 | [Put a broker between a tricked agent and its tools](week-17-broker-for-a-tricked-agent/README.md)<br>AI security, sandboxing and identity | n8n, OPA, DuckDB, Node.js | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 18 | [Prove what a dataset release is made of](week-18-dataset-release-gate/README.md)<br>AI data provenance, supply chain and governance | DuckDB, Node.js | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 18 | [Release a dataset, then take a file back](week-18-release-and-recall-a-dataset/README.md)<br>AI data provenance, supply chain and governance | DVC, Git | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 19 | [Follow one trace through a queue and explain four incidents](week-19-trace-an-agent-incident/README.md)<br>Agent observability and AI reliability | PostgreSQL, DuckDB, Node.js | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 20 | [Find out why a model server slows down](week-20-batching-under-load/README.md)<br>Inference architecture, serving and optimization | Node.js, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 20 | [Find out why GPU pods stay pending](week-20-place-gpu-pods/README.md)<br>Inference architecture, serving and optimization | OPA, Node.js, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker)<br>Kubernetes cluster |
| 21 | [Test a gateway that has to keep its budget](week-21-budget-keeping-gateway/README.md)<br>AI gateway and enterprise platform design | Mockoon, Node.js, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 21 | [Scale GPUs on the right signal, or buy answers](week-21-scale-gpus-or-buy-answers/README.md)<br>AI gateway and enterprise platform design | Node.js, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 21 | [Share two models through a real gateway](week-21-share-models-through-a-gateway/README.md)<br>AI gateway and enterprise platform design | LiteLLM, llama.cpp, PostgreSQL | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 22 | [Answer data questions without running a model's SQL](week-22-questions-to-safe-queries/README.md)<br>Structured-data agents and multimodal capabilities | n8n, Mockoon, OPA, Node.js, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 22 | [Decide which invoices need a person](week-22-route-invoices-to-review/README.md)<br>Structured-data agents and multimodal capabilities | n8n, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 23 | [Build one thin slice of an AI platform](week-23-thin-platform-slice/README.md)<br>Integrated enterprise platform build | Node.js, OPA, Mockoon, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 24 | [Run a release gate that can say no](week-24-release-that-can-say-no/README.md)<br>Resilience and platform hardening | PostgreSQL, Node.js, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 24 | [Put two model providers behind one port](week-24-two-providers-one-port/README.md)<br>Resilience and platform hardening | Node.js, Mockoon, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 25 | [Defend a capacity plan with numbers](week-25-defend-a-capacity-plan/README.md)<br>Principal-level system design and interviews | DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 26 | [Run a roadmap that listens to evidence](week-26-roadmap-that-listens/README.md)<br>Leadership, portfolio and roadmap defence | n8n, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 27 | [Find the slow part of a streaming server](week-27-find-the-slow-part/README.md)<br>Inference integration & Python performance | Node.js, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 28 | [Write an RFC that is able to fail](week-28-rfc-that-can-fail/README.md)<br>Product requirements and architecture framing | n8n, Mockoon, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 29 | [Build on a job API that says no in time](week-29-job-api-that-says-no/README.md)<br>Capacity and API design | n8n, Node.js, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 30 | [Keep one source and two copies in step](week-30-one-source-two-copies/README.md)<br>Data architecture and enterprise retrieval | PostgreSQL, OpenSearch, Qdrant, n8n, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 31 | [Handle every order once from a stream that repeats itself](week-31-orders-once-from-a-stream/README.md)<br>Messaging and workflow correctness | Apache Kafka, PostgreSQL | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 32 | [Reserve room for quiet tenants](week-32-reserve-room-for-quiet-tenants/README.md)<br>Reliability at multi-tenant scale | PostgreSQL | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 33 | [Prove a threat model with attacks that run](week-33-prove-the-threat-model/README.md)<br>Threat modeling and trusted control plane | n8n, DuckDB, Node.js | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 34 | [Follow an agent live without missing a step](week-34-follow-agent-runs-without-gaps/README.md)<br>Real-time agent events and observability | Redis Streams | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 35 | [Find the missing search result](week-35-find-the-missing-result/README.md)<br>Search/recommendation design interviews | DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 36 | [Clean, share and delete a caption library](week-36-captions-people-edit-together/README.md)<br>Collaboration and multimedia product systems | OpenRefine, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 37 | [Pay once, approve changes and notice an edited log](week-37-pay-once-and-notice-an-edited-log/README.md)<br>Payments, auditability, change management | PostgreSQL, Open Policy Agent | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 38 | [Move a model service step by step](week-38-move-a-model-service-step-by-step/README.md)<br>Migration and continual improvement strategy | Caddy, Grafana k6, llama.cpp | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 39 | [Defend a release with signed evidence](week-39-release-verdict-from-signed-evidence/README.md)<br>Principal engineer capstone defense | Cosign, Open Policy Agent | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |
| 40 | [Hand over a pilot that matches its diagram](week-40-hand-over-a-pilot-that-matches-its-diagram/README.md)<br>Provider-neutral architecture defense and customer delivery | Structurizr, LiteLLM, llama.cpp, curl, Node.js | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |

<!-- index:end -->

## Safety

Lab containers have no internet access, and the only open port is n8n's editor, on your own machine. Workflows contain no credentials, webhooks or real addresses. n8n is source-available under its Sustainable Use License: free for your own learning and internal use, but not open source.
