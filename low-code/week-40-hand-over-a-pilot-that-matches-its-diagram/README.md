# Hand over a pilot that matches its diagram

## The problem

Give a law office a working assistant and a recovery plan. Stop each provider, trace where the notes went and compare the live routes with the architecture decisions.

## What you will learn

- Compare permitted paths with observed calls.
- Check the provider log for case notes.
- Keep general questions working during an outage.
- Refuse a sensitive request when the office model fails.
- Tie decisions to checks and review triggers.
- Name an owner for each component.

## Architecture

```mermaid
flowchart LR
  Staff --> Gateway
  Gateway -->|general| Cloud[Local provider stub]
  Gateway -->|case notes or general fallback| Office[Office model]
  Diagram --> Checks
  Gateway --> Checks
```

[The diagram](workspace.dsl) declares which messages each provider may receive. [Gateway settings](litellm.yaml) enforce routing. The runner exports the diagram, sends both message types, stops the cloud stand-in, restores it and stops the office model. A sensitive request must fail closed. Staff must retry later because there is no durable queue.

## Tools and versions

Structurizr 2026.10.26 (Apache-2.0), LiteLLM 1.112.9 (MIT outside enterprise), llama.cpp (MIT, pinned server build), Qwen3 0.6B Q4_0 (Apache-2.0), curl 8.24.0 (curl licence) and Node.js 22 (MIT). The [service definitions](../compose.yaml) pin the images by digest.

## Set up

From the repository root with Docker Compose v2, inspect the download sizes. Skip the second command if the files are already cached.

```sh
sh low-code/lab.sh setup week-40
sh low-code/lab.sh setup week-40 --download
```

## Run it

```sh
sh low-code/lab.sh check week-40
```

Read the files in `low-code/.lab/week-40-hand-over-a-pilot-that-matches-its-diagram/out/` before the next run replaces them. Inspect static/index.html, the response headers and cloud-received.jsonl. Compare the observed routes with [the support plan](docs/01-after-we-leave.md).

## Experiments

Make edits in this guide's folder. Run `sh low-code/lab.sh run week-40` after an edit and restore the original before the next experiment.

### Trace a normal day

Compare normal-general.txt and normal-note.txt with the provider log.

**Done when:** You can identify both upstreams and show which text crossed the office boundary.

### Lose the provider

Run the no-second-way fault. Compare no-cloud-general.txt with the baseline.

**Done when:** You can explain why a diagram that still promises fallback now fails its check.

### Lose the office model

Run the handy-fallback fault with only the supplied synthetic notes. Inspect the provider log.

**Done when:** You can show how a successful response could violate the decision about case notes.

### Hand over ownership

Change the gateway owner in workspace.dsl to our team. Rerun and inspect the exported model.

**Done when:** The ownership check catches the departing team and you can name the permanent owner from the support plan.

## Failure modes

Each command injects a temporary fault. The runner compares the failures with the exact list in that fault's folder.

- `sh low-code/lab.sh break week-40 decided-in-a-meeting` tests whether every accepted decision names a real check and what would change it.
- `sh low-code/lab.sh break week-40 handy-fallback` tests whether a case note waits when the office model is down and whether no case note reached the cloud and whether the diagram shows exactly the paths that were used.
- `sh low-code/lab.sh break week-40 no-second-way` tests whether a general question is answered while the cloud is down and whether the diagram shows exactly the paths that were used.

## Verify your work

Restore your edits. Compare the baseline with [the checks](expected/checks.csv), then run all faults together.

```sh
sh low-code/lab.sh check week-40
sh low-code/lab.sh break week-40
```

## What is real and what is simulated

**Real:** Structurizr exports a static site and JSON. LiteLLM routes curl requests, llama.cpp runs inference and the runner kills local services.

**Simulated:** The office, case notes and cloud responses are synthetic. Both outages happen on one laptop.

## Cost, data and cleanup

No cloud account or paid calls. Setup uses bandwidth and local disk. Keep the fixtures synthetic. Remove the scratch copy and lab services with `sh low-code/lab.sh stop week-40`. Cached downloads remain.

## References

- [Structurizr DSL](https://docs.structurizr.com/dsl)
- [LiteLLM reliability](https://docs.litellm.ai/docs/proxy/reliability)
- [llama.cpp](https://github.com/ggml-org/llama.cpp)
- [curl options](https://curl.se/docs/manpage.html)
- [Node HTTP](https://nodejs.org/docs/latest-v22.x/api/http.html)
